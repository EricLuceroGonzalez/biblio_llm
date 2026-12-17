"""Fase A del Módulo 5: análisis del texto completo de los artículos (PDF).

Flujo de ``biblio-llm analyze``:

1. Lee ``articulos_clasificado_abstract.xlsx`` (salida de ``classify``).
2. Filtra con ``discriminador.txt``: una línea ``Pregunta?=YES`` por criterio;
   la columna debe llamarse exactamente como la pregunta del Módulo 4 y la celda
   debe *empezar* por el valor (``YES - motivo`` cuenta como YES).
3. Busca el PDF de cada artículo en una carpeta: por DOI leído del PDF, por el
   título dentro del PDF o por el nombre del archivo.
4. Extrae el texto de las primeras 10 páginas (máximo 15 000 caracteres) y hace
   al modelo las preguntas abiertas de ``clasificador_articulo.txt``.
5. Guarda ``articulos_clasificacion_final.xlsx`` (una columna por pregunta) en
   una carpeta nueva de ``runs/``, con un ``paper_id`` P01, P02… que después usa
   ``biblio-llm sota``.
"""

from __future__ import annotations

import difflib
import logging
import re
import shlex
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pymupdf

from biblio_llm import __version__
from biblio_llm.classify import (
    ClassifyError,
    _find_column,
    _sha256,
    _text,
    load_articles,
    load_questions,
)
from biblio_llm.config import Settings
from biblio_llm.extract import (
    DOI_COLUMNS,
    NS,
    _chat_json,
    _prompt_file,
    _write,
    _write_json,
    client_for_prompt,
    normalize_doi,
)
from biblio_llm.ollama_client import OllamaClient, OllamaError
from biblio_llm.runner import new_run_dir

logger = logging.getLogger(__name__)

OUTPUT_NAME = "articulos_clasificacion_final.xlsx"
CSV_NAME = "articulos_clasificacion_final.csv"
MAX_PAGES = 10
MAX_CHARS = 15_000
_DOI_IN_TEXT = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+", re.I)

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
}

SYSTEM_PROMPT = (
    "You are a research assistant analysing the full text of an academic paper. "
    "Answer only from the text provided. If the text does not contain the answer, "
    f'reply exactly "{NS}". Be concise (1–3 sentences) and include concrete '
    "names, numbers and units when they appear in the text."
)


def user_prompt(text: str, question: str, pages: int) -> str:
    return (
        f"Based on the following academic paper, answer the question: '{question}'\n\n"
        f"Paper text (first {pages} pages):\n{text}"
    )


# ------------------------------------------------------------- discriminador
@dataclass
class Criterion:
    column: str
    value: str

    def __str__(self) -> str:
        return f"{self.column}={self.value}"


def load_discriminator(path: Path) -> list[Criterion]:
    """Una línea ``Columna=Valor`` por criterio (se ignoran vacías y ``#``)."""
    if not path.is_file():
        raise ClassifyError(f"no existe {path}")
    criteria = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        column, sep, value = line.rpartition("=")
        if not sep or not column.strip() or not value.strip():
            raise ClassifyError(
                f"{path.name}, línea {n}: se esperaba 'Columna=Valor', hay {line!r}"
            )
        criteria.append(Criterion(column.strip(), value.strip()))
    if not criteria:
        raise ClassifyError(f"{path.name} no contiene ningún criterio")
    return criteria


def apply_discriminator(
    df: pd.DataFrame, criteria: list[Criterion]
) -> tuple[pd.DataFrame, list[tuple[str, int]]]:
    """Filas que cumplen todos los criterios y cuántas quedan tras cada uno."""
    for c in criteria:  # todas las columnas antes de filtrar
        if c.column not in df.columns:
            close = difflib.get_close_matches(c.column, map(str, df.columns), n=1)
            hint = f" ¿Querías decir {close[0]!r}?" if close else ""
            raise ClassifyError(
                f"el discriminador usa la columna {c.column!r}, que no existe en "
                f"el Excel.{hint} El nombre debe coincidir EXACTO con una pregunta "
                "de tu clasificador.txt del Módulo 4."
            )
    steps = []
    for c in criteria:
        wanted = c.value.upper()
        # astype(bool): con 0 filas, map() devuelve float y pandas no filtraría
        keep = df[c.column].map(lambda v, w=wanted: _text(v).upper().startswith(w))
        df = df[keep.astype(bool)]
        steps.append((str(c), len(df)))
    return df, steps


# ---------------------------------------------------------------------- PDFs
def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def _tokens(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) > 3}


@dataclass
class PdfInfo:
    path: Path
    dois: set[str]
    head: str  # texto normalizado de las 2 primeras páginas + título de metadatos
    error: str = ""


def index_pdfs(folder: Path) -> list[PdfInfo]:
    """DOIs y texto inicial de cada PDF de la carpeta (y subcarpetas)."""
    if not folder.is_dir():
        raise ClassifyError(f"no existe la carpeta de PDFs {folder}")
    infos = []
    for path in sorted(folder.rglob("*.pdf")):
        if path.name.startswith("."):
            continue
        try:
            with pymupdf.open(path) as doc:
                text = "".join(doc[i].get_text() for i in range(min(2, doc.page_count)))
                title = (doc.metadata or {}).get("title") or ""
        except Exception as exc:  # PDF dañado: se registra y se sigue
            infos.append(PdfInfo(path, set(), "", f"no se pudo abrir: {exc}"))
            continue
        dois = {
            normalize_doi(m.rstrip(".,;)]}")).lower()
            for m in _DOI_IN_TEXT.findall(text)
        }
        infos.append(PdfInfo(path, dois - {""}, _norm(f"{title} {text}")))
    return infos


def match_pdf(
    title: str, doi: str, pdfs: list[PdfInfo], used: set[Path]
) -> tuple[PdfInfo | None, str]:
    """PDF de un artículo y cómo se encontró: ``doi``, ``título`` o ``nombre``."""
    free = [p for p in pdfs if p.path not in used and not p.error]
    if doi:
        for p in free:
            if doi.lower() in p.dois:
                return p, "doi"
    norm_title = _norm(title)
    if len(norm_title) > 20:
        for p in free:
            if norm_title in p.head:
                return p, "título"
    wanted = _tokens(title)
    if wanted:
        scored = [(len(wanted & _tokens(p.path.stem)) / len(wanted), p) for p in free]
        score, best = max(scored, key=lambda t: t[0], default=(0.0, None))
        if best is not None and score >= 0.6:
            return best, f"nombre ({score:.0%})"
    return None, ""


def pdf_text(path: Path, max_pages: int, max_chars: int) -> str:
    with pymupdf.open(path) as doc:
        text = "\n".join(
            doc[i].get_text() for i in range(min(max_pages, doc.page_count))
        )
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_chars]


# ------------------------------------------------------------------ proceso
def ask_open(client: OllamaClient, text: str, question: str, pages: int) -> str:
    """Respuesta abierta; nunca lanza (los fallos quedan como ``Error: …``)."""
    user = user_prompt(text, question, pages)
    try:
        data = _chat_json(
            client_for_prompt(client, user), SYSTEM_PROMPT, user, ANSWER_SCHEMA
        )
    except OllamaError as exc:
        return f"Error: {exc}"
    answer = re.sub(r"\s+", " ", str(data.get("answer", ""))).strip()
    return answer or NS


@dataclass
class AnalyzeSummary:
    run_dir: Path
    output: Path
    total: int
    steps: list[tuple[str, int]]
    matches: dict[str, dict[str, str]] = field(default_factory=dict)
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    unused_pdfs: list[str] = field(default_factory=list)
    interrupted: bool = False

    @property
    def with_pdf(self) -> int:
        return sum(bool(m["pdf"]) for m in self.matches.values())

    @property
    def ok(self) -> bool:
        return (
            not self.interrupted
            and self.with_pdf == len(self.matches)
            and all(c["error"] == 0 for c in self.counts.values())
        )


def analyze(
    settings: Settings,
    input_path: Path,
    discriminator_path: Path,
    questions_path: Path,
    pdf_dir: Path,
    *,
    max_pages: int = MAX_PAGES,
    max_chars: int = MAX_CHARS,
    limit: int | None = None,
    command: str = "",
    client: OllamaClient | None = None,
) -> AnalyzeSummary:
    df, _, title_col = load_articles(input_path)
    total = len(df)
    criteria = load_discriminator(discriminator_path)
    questions = load_questions(questions_path)
    df, steps = apply_discriminator(df, criteria)
    if limit:
        df = df.head(limit)
    if df.empty:
        raise ClassifyError(
            "ningún artículo cumple el discriminador: "
            + " → ".join(f"{c}: {n}" for c, n in steps)
        )
    pdfs = index_pdfs(pdf_dir)
    for p in pdfs:
        if p.error:
            logger.warning("%s: %s", p.path.name, p.error)

    client = client or OllamaClient(settings)
    digest = client.model_digest()
    if digest is None:
        raise OllamaError(
            f"el modelo {settings.model} no está instalado: "
            f"ejecuta `ollama pull {settings.model}`"
        )

    run_dir = new_run_dir(settings.runs_dir, f"analisis {input_path.stem}")
    (run_dir / "discriminador.txt").write_text(
        discriminator_path.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (run_dir / "clasificador_articulo.txt").write_text(
        "\n".join(questions) + "\n", encoding="utf-8"
    )
    _prompt_file(
        run_dir / "prompt.txt",
        SYSTEM_PROMPT,
        user_prompt("<texto del PDF>", "<pregunta>", max_pages),
    )

    doi_col = _find_column(df, DOI_COLUMNS)
    width = max(2, len(str(len(df))))
    s = AnalyzeSummary(run_dir, run_dir / OUTPUT_NAME, total, steps)
    answers: dict[str, list[str]] = {q: [] for q in questions}
    used: set[Path] = set()
    done = 0
    try:
        for n, (_, row) in enumerate(df.iterrows(), start=1):
            pid = f"P{n:0{width}d}"
            title = _text(row.get(title_col)) if title_col else ""
            doi = normalize_doi(_text(row.get(doi_col))) if doi_col else ""
            pdf, how = match_pdf(title, doi, pdfs, used)
            s.matches[pid] = {
                "title": title,
                "doi": doi,
                "pdf": pdf.path.name if pdf else "",
                "match": how,
                "sha256": _sha256(pdf.path) if pdf else "",
            }
            logger.info("[%d/%d] %s %s", n, len(df), pid, title[:60])
            text = ""
            if pdf is None:
                logger.warning("    sin PDF")
            else:
                used.add(pdf.path)
                logger.info("    PDF: %s (por %s)", pdf.path.name, how)
                text = pdf_text(pdf.path, max_pages, max_chars)
                _write(run_dir / "textos" / f"{pid}.txt", text + "\n")
                if not text:
                    logger.warning("    el PDF no tiene texto (¿escaneado?)")
            for question in questions:
                if pdf is None:
                    answer = "SKIPPED - sin PDF"
                elif not text:
                    answer = "SKIPPED - PDF sin texto (¿escaneado?)"
                else:
                    answer = ask_open(client, text, question, max_pages)
                answers[question].append(answer)
                logger.info("    %s → %s", question[:50], answer[:70])
            done = n
    except KeyboardInterrupt:
        s.interrupted = True
        logger.warning("Interrumpido: se guardan los artículos ya analizados.")

    out = df.head(done).copy()
    out.insert(0, "paper_id", list(s.matches)[:done])
    out.insert(1, "pdf", [m["pdf"] for m in list(s.matches.values())[:done]])
    for question in questions:
        out[question] = answers[question][:done]
    out.to_excel(s.output, index=False)
    # Copia en CSV para leerla sin Excel (utf-8-sig: Excel respeta los acentos)
    out.to_csv(run_dir / CSV_NAME, index=False, encoding="utf-8-sig")

    for q in questions:
        values = answers[q][:done]
        s.counts[q] = {
            "answered": sum(
                not v.startswith(("Error:", "SKIPPED")) and v != NS for v in values
            ),
            NS: sum(v == NS for v in values),
            "skipped": sum(v.startswith("SKIPPED") for v in values),
            "error": sum(v.startswith("Error:") for v in values),
        }
    s.unused_pdfs = [p.path.name for p in pdfs if p.path not in used]
    _write_json(
        run_dir / "meta.json",
        {
            "tool": f"biblio-llm {__version__}",
            "date": datetime.now().isoformat(timespec="seconds"),
            "command": command,
            "input": {"path": str(input_path), "sha256": _sha256(input_path)},
            "output": {"file": OUTPUT_NAME, "csv": CSV_NAME},
            "discriminator": [str(c) for c in criteria],
            "filter_steps": steps,
            "pdf_dir": str(pdf_dir),
            "max_pages": max_pages,
            "max_chars": max_chars,
            "model": settings.model,
            "model_digest": digest,
            "options": {
                "think": settings.think,
                "temperature": settings.temperature,
                "seed": settings.seed,
            },
            "papers": s.matches,
            "unused_pdfs": s.unused_pdfs,
            "counts": s.counts,
            "interrupted": s.interrupted,
        },
    )
    return s


# ----------------------------------------------------------------------- CLI
def add_parser(sub: Any) -> None:
    """Registra el subcomando ``analyze`` en la CLI."""
    a = sub.add_parser(
        "analyze", help="M5 fase A: discriminador + preguntas abiertas sobre los PDFs"
    )
    a.add_argument(
        "input", type=Path, help="articulos_clasificado_abstract.xlsx (de classify)"
    )
    a.add_argument("--pdfs", type=Path, required=True, help="carpeta con los PDFs")
    a.add_argument(
        "--discriminador",
        type=Path,
        default=Path("discriminador.txt"),
        help="criterios 'Pregunta?=YES', uno por línea (por defecto discriminador.txt)",
    )
    a.add_argument(
        "--preguntas",
        type=Path,
        default=Path("clasificador_articulo.txt"),
        help="preguntas abiertas, una por línea "
        "(por defecto clasificador_articulo.txt)",
    )
    a.add_argument("--max-paginas", type=int, default=MAX_PAGES, dest="max_pages")
    a.add_argument("--max-caracteres", type=int, default=MAX_CHARS, dest="max_chars")
    a.add_argument("--limit", type=int, help="analizar solo los N primeros")
    think = a.add_mutually_exclusive_group()
    think.add_argument("--think", dest="think", action="store_true", default=None)
    think.add_argument("--no-think", dest="think", action="store_false")


def run_cli(args: Any, settings: Settings) -> int:
    """Ejecuta ``biblio-llm analyze``; devuelve el código de salida."""
    if args.think is not None:
        settings = settings.model_copy(update={"think": args.think})
    try:
        s = analyze(
            settings,
            args.input,
            args.discriminador,
            args.preguntas,
            args.pdfs,
            max_pages=args.max_pages,
            max_chars=args.max_chars,
            limit=args.limit,
            command="biblio-llm " + shlex.join(sys.argv[1:]),
        )
    except (ClassifyError, OllamaError) as exc:
        print(f"✗ {exc}")
        return 2
    print(f"\nArtículos en la entrada: {s.total}")
    for criterion, n in s.steps:
        print(f"  {criterion[:70]:<70} → quedan {n}")
    print(f"Con PDF: {s.with_pdf}/{len(s.matches)}")
    for pid, m in s.matches.items():
        if not m["pdf"]:
            print(f"  ✗ {pid} sin PDF: {m['title'][:70]}")
    for question, c in s.counts.items():
        extra = "".join(f" · {k}: {c[k]}" for k in (NS, "skipped", "error") if c[k])
        print(f"  {question[:60]:<60} respondidas: {c['answered']}{extra}")
    if s.unused_pdfs:
        print(f"PDFs de la carpeta sin usar: {len(s.unused_pdfs)}")
    print(f"\nResultado en {s.output}")
    return 0 if s.ok else 1
