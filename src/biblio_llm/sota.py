"""Fase B del Módulo 5: borrador del estado del arte con citas y referencias.

Flujo de ``biblio-llm sota`` (Guía Operativa §4 y plantillas §7):

1. **Metadatos** (paso 1 de la Guía Práctica): autores, año, título, venue, DOI y
   URL reales, consultados en Crossref por DOI (o leídos de ``--metadata``).
   Nunca los genera el modelo.
2. **Fichas** (paso 2): se reutilizan las del Módulo 4 (``--fichas``) cuando
   coinciden por DOI o título; si no, se extraen del abstract. Se añaden las
   respuestas abiertas de ``biblio-llm analyze`` (texto completo).
3. **Outline** (7.1), **ledger de claims** (7.2) y **secciones** (7.3), cada uno
   forzado por JSON Schema y comprobado con código: toda cita ``[Pxx]`` debe
   existir y cada párrafo de las secciones centrales debe citar.
4. **Verificación** (7.4): comprobaciones con código + verificador LLM; las
   secciones con problemas se redactan de nuevo con esos problemas como
   feedback y se verifica otra vez. Todo queda en ``issues.md``.
5. **Bibliografía APA** (7.5): la formatea el código desde los metadatos, así
   que no puede inventar autores, años ni DOIs. Lo que falta se marca.

Todo queda en una carpeta nueva de ``runs/``. Con ``--entrega`` se copia lo que
pide la Guía Práctica del Módulo 5 (§12) con sus nombres.
"""

from __future__ import annotations

import csv
import difflib
import json
import logging
import re
import shlex
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from biblio_llm import __version__
from biblio_llm.analyze import OUTPUT_NAME as ANALYSIS_XLSX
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
    CONTENT_FIELDS,
    DOI_COLUMNS,
    NS,
    YEAR_COLUMNS,
    Check,
    Paper,
    _ask_checked,
    _chat_json,
    _check_item,
    _status_line,
    _with_feedback,
    _write,
    _write_json,
    client_for_prompt,
    extract_one,
    normalize_doi,
    parse_year,
    schema_errors,
)
from biblio_llm.ollama_client import OllamaClient, OllamaError
from biblio_llm.runner import new_run_dir, slugify

logger = logging.getLogger(__name__)

ESTRUCTURAS = {
    "tematico": "thematic: one section per sub-topic or research question",
    "metodologico": "methodological: one section per family of techniques",
    "datos": "by data/setup: one section per type of dataset or scenario",
    "hibrido": "hybrid: one section per theme and, within each theme, compare "
    "methods or setups",
}
SECCIONES = (3, 6)
CLAIMS = (8, 15)
PALABRAS = (600, 1200)
CORPUS = (6, 10)  # Guía Práctica, paso 0: ideal 6–10 (4–5 para empezar)
PARRAFOS = {"intro": (1, 2), "body": (3, 6), "synthesis": (1, 2)}  # paso 5
METADATA_COLUMNS = [
    "paper_id",
    "authors",
    "year",
    "title",
    "venue",
    "volume",
    "issue",
    "pages",
    "doi",
    "url",
]
REQUIRED_METADATA = ["authors", "year", "title", "venue"]
CROSSREF = "https://api.crossref.org/works/"
ISSUE_TYPES = [
    "uncited_claim",
    "missing_reference",
    "contradiction",
    "inconsistent_term",
    "redundancy",
    "catalog",
    "missing_transition",
    "logic_gap",
    "other",
]

_CITE_RE = re.compile(r"\[(P\d{2,}(?:\s*[,;]\s*P\d{2,})*)\]")
_ID_RE = re.compile(r"P\d{2,}")
_STR = {"type": "string", "minLength": 1}

# --------------------------------------------------------------- esquemas
OUTLINE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": _STR,
        "sections": {
            "type": "array",
            "minItems": SECCIONES[0],
            "maxItems": SECCIONES[1],
            "items": {
                "type": "object",
                "properties": {
                    "title": _STR,
                    "objective": _STR,
                    "bullets": {
                        "type": "array",
                        "items": _STR,
                        "minItems": 2,
                        "maxItems": 4,
                    },
                    "papers": {"type": "array", "items": _STR},
                },
                "required": ["title", "objective", "bullets", "papers"],
            },
        },
    },
    "required": ["title", "sections"],
}

CLAIMS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "minItems": CLAIMS[0],
            "maxItems": CLAIMS[1],
            "items": {
                "type": "object",
                "properties": {
                    "text": _STR,
                    "support": {"type": "array", "items": _STR},
                    "status": {"type": "string", "enum": ["SUPPORTED", "UNSUPPORTED"]},
                    "note": {"type": "string"},
                },
                "required": ["text", "support", "status", "note"],
            },
        }
    },
    "required": ["claims"],
}


def section_schema(paragraphs: tuple[int, int]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "paragraphs": {
                "type": "array",
                "items": _STR,
                "minItems": paragraphs[0],
                "maxItems": paragraphs[1],
            }
        },
        "required": ["paragraphs"],
    }


VERIFIER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ISSUE_TYPES},
                    "section": {"type": "string"},
                    "description": _STR,
                    "suggested_fix": {"type": "string"},
                },
                "required": ["type", "section", "description", "suggested_fix"],
            },
        }
    },
    "required": ["issues"],
}

# ---------------------------------------------------------------- prompts
RULES = (
    "Do not invent content outside the records. Use only the paper_id values "
    "given (P01, P02…)."
)


def outline_system() -> str:
    return (
        "You build the outline of a state-of-the-art review from structured paper "
        f"records. {RULES} Return ONLY valid JSON. Write in English."
    )


def outline_user(
    objetivo: str,
    estructura: str,
    records: list[dict[str, Any]],
    alcance: str = "",
) -> str:
    return (
        f"Build an outline with a title and {SECCIONES[0]}–{SECCIONES[1]} sections, "
        "each with an objective and 2–4 bullets.\n"
        "- The first section is the introduction (scope and motivation).\n"
        "- The middle sections must COMPARE approaches across papers, following "
        "the organization principle; never one section per paper. Prefer 1–2 "
        "middle sections: the whole review must stay within "
        f"{PALABRAS[0]}–{PALABRAS[1]} words.\n"
        "- The last section is a synthesis with cross-cutting patterns and 1–2 "
        "research gaps.\n"
        "- papers: the paper_id values each section draws on (all papers for the "
        "introduction and the synthesis).\n\n"
        f"INPUT:\n- objective of the review: {objetivo}\n"
        + (f"- scope (what is in and out): {alcance}\n" if alcance else "")
        + f"- organization principle: {ESTRUCTURAS[estructura]}\n"
        f"- paper records:\n{json.dumps(records, ensure_ascii=False, indent=2)}"
    )


def claims_system() -> str:
    return (
        "You build a ledger of claims for a state-of-the-art review. Each claim "
        f"must be backed by the paper records. {RULES} Return ONLY valid JSON. "
        "Write in English."
    )


def claims_user(records: list[dict[str, Any]]) -> str:
    return (
        f"Write {CLAIMS[0]}–{CLAIMS[1]} short claims (one sentence each) that a "
        "review of these papers could make: comparisons, patterns, trends and "
        "gaps.\n"
        "- support: the paper_id values whose records back the claim.\n"
        "- status: SUPPORTED if the records clearly back it; otherwise "
        "UNSUPPORTED with an empty support list.\n"
        "- note: for UNSUPPORTED claims, why the evidence is missing; otherwise "
        "an empty string.\n\n"
        f"INPUT (records):\n{json.dumps(records, ensure_ascii=False, indent=2)}"
    )


def section_system() -> str:
    return (
        "You write ONE section of an academic state-of-the-art review. Neutral "
        "academic tone, clear sentences, no filler, nothing invented. Write by "
        "approach, not by paper: papers enter as evidence. Every relevant "
        "statement carries a citation by ID such as [P01] or [P01, P03]. "
        f"{RULES} Return ONLY valid JSON. Write in English."
    )


def section_user(
    section: dict[str, Any],
    role: str,
    paragraphs: tuple[int, int],
    words: int,
    records: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    unsupported: list[dict[str, Any]],
    alcance: str = "",
    previous: str = "",
) -> str:
    role_text = {
        "intro": "This is the INTRODUCTION: scope, motivation and how the review "
        "is organized.",
        "body": "This is a COMPARATIVE section. Organize each paragraph around one "
        "approach or aspect and contrast several papers in it; never write one "
        "paragraph per paper (no catalogue). Open with a transition sentence that "
        "links to the previous section and end with a one-sentence "
        "mini-conclusion.",
        "synthesis": "This is the final SYNTHESIS: cross-cutting patterns and 1–2 "
        "research gaps, each with the evidence that reveals it. Open with a "
        "transition that summarizes what the previous sections showed.",
    }[role]
    lines = [
        role_text,
        f"Write {paragraphs[0]}–{paragraphs[1]} paragraphs, about {words} words "
        "in total.",
        "",
        "INPUT:",
        f"- section title: {section['title']}",
        f"- section objective: {section['objective']}",
        f"- points to cover: {'; '.join(section['bullets'])}",
    ]
    if alcance and role == "intro":
        lines.append(f"- scope of the review (what is in and out): {alcance}")
    if previous:
        lines.append(f"- previous section: {previous}")
    lines += [
        "- relevant papers (records):",
        json.dumps(records, ensure_ascii=False, indent=2),
        "- relevant claims:",
        json.dumps(claims, ensure_ascii=False, indent=2),
    ]
    if unsupported:
        lines += [
            "- UNSUPPORTED claims (never state them as facts; you may only "
            "mention them as open questions):",
            json.dumps([c["text"] for c in unsupported], ensure_ascii=False),
        ]
    return "\n".join(lines)


def verifier_system() -> str:
    return (
        "Act as a strict reviewer. Do NOT rewrite the text. List problems only. "
        "Return ONLY valid JSON. Write in English."
    )


def verifier_user(draft: str, ids: list[str], sections: list[str]) -> str:
    return (
        "Check: (i) claims without citation, (ii) citations that are not in the "
        "list of available IDs, (iii) internal contradictions, (iv) inconsistent "
        "terms, (v) redundancy, (vi) catalogue style (one paragraph per paper "
        "instead of comparing approaches), (vii) comparative sections without a "
        "transition or a closing mini-conclusion, (viii) logical jumps.\n"
        "- section: the exact title of the section where the problem is, or "
        '"global".\n'
        "- suggested_fix: a short fix, not a full rewrite.\n"
        "Return an empty list if there are no problems.\n\n"
        f"INPUT:\n- section titles: {json.dumps(sections, ensure_ascii=False)}\n"
        f"- available IDs: {', '.join(ids)}\n"
        f"- text with [Pxx] citations:\n{draft}"
    )


# -------------------------------------------------------------- metadatos
def _given_initials(given: str) -> str:
    """``Ana María`` → ``A. M.``; ``Jean-Paul`` → ``J.-P.``"""
    parts = []
    for name in given.split():
        pieces = [p for p in name.split("-") if p]
        parts.append("-".join(f"{p[0].upper()}." for p in pieces))
    return " ".join(parts)


def crossref_metadata(
    doi: str, session: requests.Session, email: str | None
) -> dict[str, str]:
    """Metadatos reales de Crossref (campos vacíos si Crossref no los tiene)."""
    agent = f"biblio-llm/{__version__}" + (f" (mailto:{email})" if email else "")
    response = session.get(CROSSREF + doi, headers={"User-Agent": agent}, timeout=30)
    response.raise_for_status()
    msg = response.json()["message"]
    authors = []
    for a in msg.get("author", []):
        if a.get("family"):
            given = _given_initials(a.get("given", ""))
            authors.append(f"{a['family']}, {given}".strip(", "))
        elif a.get("name"):
            authors.append(a["name"])
    year = ""
    for key in ("published-print", "published-online", "issued", "created"):
        parts = (msg.get(key) or {}).get("date-parts") or [[None]]
        if parts[0] and parts[0][0]:
            year = str(parts[0][0])
            break
    return {
        "authors": "; ".join(authors),
        "year": year,
        "title": re.sub(r"\s+", " ", (msg.get("title") or [""])[0]).strip(),
        "venue": (msg.get("container-title") or [""])[0],
        "volume": msg.get("volume", ""),
        "issue": msg.get("issue", ""),
        "pages": msg.get("page", ""),
    }


def _tokens(text: str) -> set[str]:
    return {w for w in re.sub(r"[\W_]+", " ", text.lower()).split() if len(w) > 3}


def build_metadata(
    papers: list[Paper],
    *,
    use_crossref: bool,
    email: str | None,
    session: requests.Session | None = None,
) -> tuple[list[dict[str, str]], list[str]]:
    """Una fila de metadatos por artículo y avisos de lo que falta o no cuadra."""
    session = session or requests.Session()
    rows, warnings = [], []
    for p in papers:
        row = {c: "" for c in METADATA_COLUMNS}
        row.update(
            paper_id=p.paper_id,
            title=p.title,
            year=str(p.year or ""),
            doi=p.doi,
            url=p.url,
        )
        if p.doi and use_crossref:
            try:
                found = crossref_metadata(p.doi, session, email)
            except (requests.RequestException, ValueError, KeyError) as exc:
                warnings.append(
                    f"{p.paper_id}: Crossref no respondió para {p.doi}: {exc}"
                )
            else:
                mine, theirs = _tokens(p.title), _tokens(found["title"])
                if mine and theirs and len(mine & theirs) / len(mine) < 0.5:
                    warnings.append(
                        f"{p.paper_id}: el título de Crossref no coincide con el de "
                        f"tu archivo; revisa el DOI {p.doi} ({found['title'][:60]!r})"
                    )
                row.update({k: v for k, v in found.items() if v})
        elif not p.doi:
            warnings.append(
                f"{p.paper_id}: sin DOI; completa a mano sus metadatos en metadata.csv "
                "y vuelve a ejecutar con --metadata"
            )
        missing = [c for c in REQUIRED_METADATA if not row[c]]
        if missing:
            warnings.append(f"{p.paper_id}: faltan {', '.join(missing)}")
        rows.append(row)
    return rows, warnings


def read_metadata(path: Path, ids: list[str]) -> tuple[list[dict[str, str]], list[str]]:
    """``metadata.csv`` revisado a mano; debe tener una fila por ``paper_id``."""
    if not path.is_file():
        raise ClassifyError(f"no existe {path}")
    with path.open(encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(2048)
        fh.seek(0)
        sep = (
            ";"
            if sample.split("\n", 1)[0].count(";") > sample.split("\n", 1)[0].count(",")
            else ","
        )
        found = {r["paper_id"].strip(): r for r in csv.DictReader(fh, delimiter=sep)}
    missing_ids = [i for i in ids if i not in found]
    if missing_ids:
        raise ClassifyError(f"{path.name} no tiene filas para {', '.join(missing_ids)}")
    rows, warnings = [], []
    for pid in ids:
        row = {c: (found[pid].get(c) or "").strip() for c in METADATA_COLUMNS}
        missing = [c for c in REQUIRED_METADATA if not row[c]]
        if missing:
            warnings.append(f"{pid}: faltan {', '.join(missing)}")
        rows.append(row)
    return rows, warnings


def write_metadata(rows: list[dict[str, str]], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=METADATA_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


# ----------------------------------------------------------------- APA
def _apa_authors(authors: list[str]) -> str:
    if len(authors) == 1:
        return authors[0]
    if len(authors) <= 20:
        return ", ".join(authors[:-1]) + ", & " + authors[-1]
    return ", ".join(authors[:19]) + ", … " + authors[-1]


def apa_reference(m: dict[str, str]) -> str:
    """Referencia APA 7 desde metadatos; lo que falta se marca, no se inventa."""
    authors = [a.strip() for a in m["authors"].split(";") if a.strip()]
    who = _apa_authors(authors) if authors else "[MISSING: authors]"
    year = m["year"] or "n.d."
    title = (m["title"] or "[MISSING: title]").rstrip(".")
    ref = f"{who} ({year}). {title}."
    if m["venue"]:
        ref += f" *{m['venue']}*"
        if m["volume"]:
            ref += f", *{m['volume']}*"
            if m["issue"]:
                ref += f"({m['issue']})"
        if m["pages"]:
            ref += f", {m['pages'].replace('-', '–')}"
        ref += "."
    else:
        ref += " [MISSING: venue]."
    if m["doi"]:
        ref += f" https://doi.org/{m['doi']}"
    elif m["url"]:
        ref += f" {m['url']}"
    return ref


def apa_in_text(m: dict[str, str]) -> str:
    """Parte de una cita en el texto: ``Pérez, 2023`` / ``Pérez & Li`` / ``et al.``"""
    families = [a.split(",")[0].strip() for a in m["authors"].split(";") if a.strip()]
    if not families:
        who = (m["title"] or m["paper_id"])[:40]
    elif len(families) == 1:
        who = families[0]
    elif len(families) == 2:
        who = f"{families[0]} & {families[1]}"
    else:
        who = f"{families[0]} et al."
    return f"{who}, {m['year'] or 'n.d.'}"


def to_apa_citations(text: str, meta: dict[str, dict[str, str]]) -> str:
    """Convierte ``[P01, P03]`` en ``(Pérez, 2023; Li et al., 2021)``."""

    def repl(match: re.Match[str]) -> str:
        ids = _ID_RE.findall(match.group(1))
        return (
            "(" + "; ".join(apa_in_text(meta[i]) if i in meta else i for i in ids) + ")"
        )

    return _CITE_RE.sub(repl, text)


# ------------------------------------------------------------- comprobaciones
def cited_ids(text: str) -> list[str]:
    return [i for m in _CITE_RE.finditer(text) for i in _ID_RE.findall(m.group(1))]


def validate_outline(outline: dict[str, Any], ids: set[str]) -> Check:
    problems = schema_errors(outline, OUTLINE_SCHEMA)
    warnings: list[str] = []
    if problems:
        return problems, warnings
    used: set[str] = set()
    for n, s in enumerate(outline["sections"], start=1):
        unknown = sorted(set(s["papers"]) - ids)
        if unknown:
            problems.append(
                f"sección {n} ({s['title']!r}): {', '.join(unknown)} no existen"
            )
        used |= set(s["papers"]) & ids
        if 1 < n < len(outline["sections"]) and len(set(s["papers"]) & ids) < 2:
            warnings.append(
                f"sección {n} ({s['title']!r}) usa menos de 2 artículos: no compara"
            )
    for pid in sorted(ids - used):
        warnings.append(f"{pid} no aparece en ninguna sección")
    return problems, warnings


def validate_claims(claims: dict[str, Any], ids: set[str]) -> Check:
    problems = schema_errors(claims, CLAIMS_SCHEMA)
    warnings: list[str] = []
    if problems:
        return problems, warnings
    for n, c in enumerate(claims["claims"], start=1):
        unknown = sorted(set(c["support"]) - ids)
        if unknown:
            problems.append(f"claim {n}: cita {', '.join(unknown)}, que no existen")
        if c["status"] == "SUPPORTED" and not c["support"]:
            problems.append(f"claim {n}: SUPPORTED sin artículos de soporte")
        if c["status"] == "UNSUPPORTED" and c["support"]:
            warnings.append(f"claim {n}: UNSUPPORTED pero con soporte {c['support']}")
    return problems, warnings


def validate_section(
    data: dict[str, Any], schema: dict[str, Any], role: str, ids: set[str]
) -> Check:
    problems = schema_errors(data, schema)
    warnings: list[str] = []
    if problems:
        return problems, warnings
    for n, para in enumerate(data["paragraphs"], start=1):
        unknown = sorted(set(cited_ids(para)) - ids)
        if unknown:
            problems.append(f"párrafo {n}: cita {', '.join(unknown)}, que no existen")
        if not cited_ids(para):
            bare = _ID_RE.findall(para)
            if bare:
                problems.append(
                    f"párrafo {n}: cita {', '.join(bare)} sin corchetes; usa [P01]"
                )
            elif role == "body":
                problems.append(f"párrafo {n}: no tiene ninguna cita [Pxx]")
            else:
                warnings.append(f"párrafo {n}: no tiene ninguna cita [Pxx]")
    return problems, warnings


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", _CITE_RE.sub("", text)))


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def unsupported_in_text(
    sections: list[dict[str, Any]], unsupported: list[dict[str, Any]]
) -> list[tuple[str, str]]:
    """(sección, claim) de claims UNSUPPORTED que el texto afirma con cita."""
    found = []
    for claim in unsupported:
        wanted = _tokens(claim["text"])
        if len(wanted) < 3:
            continue
        for sec in sections:
            for sentence in _sentences(" ".join(sec["paragraphs"])):
                if (
                    cited_ids(sentence)
                    and len(wanted & _tokens(sentence)) / len(wanted) >= 0.7
                ):
                    found.append((sec["title"], claim["id"]))
    return found


@dataclass
class Issue:
    section: str  # título de la sección o "global"
    kind: str
    description: str
    fix: str = ""
    source: str = "código"  # código | verificador LLM


def code_issues(
    sections: list[dict[str, Any]],
    ids: set[str],
    unsupported: list[dict[str, Any]],
    words: int,
) -> list[Issue]:
    issues = []
    for sec in sections:
        problems, _ = validate_section(
            {"paragraphs": sec["paragraphs"]},
            section_schema((1, 99)),
            sec["role"],
            ids,
        )
        issues += [Issue(sec["title"], "uncited_claim", p) for p in problems]
        low, high = PARRAFOS[sec["role"]]
        n = len(sec["paragraphs"])
        if not low <= n <= high:
            issues.append(
                Issue(
                    sec["title"],
                    "other",
                    f"tiene {n} párrafos (la guía pide {low}–{high} en esta sección)",
                    f"escribe entre {low} y {high} párrafos",
                )
            )
        if sec["role"] == "body" and is_catalog(sec["paragraphs"]):
            issues.append(
                Issue(
                    sec["title"],
                    "catalog",
                    "cada párrafo habla de un solo artículo: es un catálogo, no "
                    "una comparación",
                    "organiza los párrafos por enfoque y compara varios "
                    "artículos en cada uno",
                )
            )
    for title, cid in unsupported_in_text(sections, unsupported):
        issues.append(
            Issue(
                title,
                "uncited_claim",
                f"el texto afirma el claim UNSUPPORTED {cid} como un hecho",
                "preséntalo como pregunta abierta o elimínalo",
            )
        )
    if not PALABRAS[0] <= words <= PALABRAS[1]:
        issues.append(
            Issue(
                "global",
                "other",
                f"el borrador tiene {words} palabras "
                f"(se piden {PALABRAS[0]}–{PALABRAS[1]})",
                "acorta o amplía las secciones centrales",
            )
        )
    return issues


def is_catalog(paragraphs: list[str]) -> bool:
    """Texto tipo catálogo: ≥2 párrafos y cada uno cita un único artículo distinto."""
    cited = [set(cited_ids(p)) for p in paragraphs]
    cited = [c for c in cited if c]
    if len(cited) < 2 or any(len(c) != 1 for c in cited):
        return False
    return len(set().union(*cited)) == len(cited)


def _section_for(name: str, titles: list[str]) -> str:
    if name in titles:
        return name
    close = difflib.get_close_matches(name, titles, n=1, cutoff=0.6)
    return close[0] if close else "global"


# ------------------------------------------------------------------ entrada
def load_corpus(path: Path) -> tuple[list[Paper], pd.DataFrame, list[str], Path]:
    """Artículos del run de ``analyze`` (carpeta o Excel) con sus ``paper_id``."""
    run_dir = path if path.is_dir() else path.parent
    xlsx = path / ANALYSIS_XLSX if path.is_dir() else path
    df, abstract_col, title_col = load_articles(xlsx)
    if "paper_id" not in df.columns:
        raise ClassifyError(
            f"{xlsx.name} no tiene columna paper_id: "
            "usa la salida de biblio-llm analyze"
        )
    qfile = run_dir / "clasificador_articulo.txt"
    questions = load_questions(qfile) if qfile.is_file() else []
    doi_col = _find_column(df, DOI_COLUMNS)
    year_col = _find_column(df, YEAR_COLUMNS)
    papers = []
    for _, row in df.iterrows():
        doi = normalize_doi(_text(row.get(doi_col))) if doi_col else ""
        papers.append(
            Paper(
                paper_id=_text(row["paper_id"]),
                title=_text(row.get(title_col)) if title_col else "",
                abstract=_text(row.get(abstract_col)),
                year=parse_year(row.get(year_col)) if year_col else None,
                doi=doi,
                url=f"https://doi.org/{doi}" if doi else "",
            )
        )
    return papers, df, [q for q in questions if q in df.columns], xlsx


def reuse_fichas(folder: Path | None) -> list[dict[str, Any]]:
    if folder is None:
        return []
    if not folder.is_dir():
        raise ClassifyError(f"no existe la carpeta de fichas {folder}")
    return [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))
    ]


def _find_ficha(paper: Paper, fichas: list[dict[str, Any]]) -> dict[str, Any] | None:
    for f in fichas:
        doi = (f.get("source") or {}).get("doi", "")
        if paper.doi and doi and doi.lower() == paper.doi.lower():
            return f
    mine = _tokens(paper.title)
    for f in fichas:
        theirs = _tokens(f.get("title", ""))
        if mine and theirs and mine == theirs:
            return f
    return None


# ------------------------------------------------------------------ proceso
@dataclass
class SotaSummary:
    run_dir: Path
    papers: int = 0
    reused: int = 0
    metadata_warnings: list[str] = field(default_factory=list)
    outline: dict[str, Any] | None = None
    outline_check: Check | None = None
    claims: dict[str, Any] | None = None
    claims_check: Check | None = None
    sections: list[dict[str, Any]] = field(default_factory=list)
    round1: list[Issue] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    round2: list[Issue] = field(default_factory=list)
    words: int = 0
    missing_refs: list[str] = field(default_factory=list)
    entrega: Path | None = None
    error: str = ""
    alcance: str = ""
    corpus_warning: str = ""

    @property
    def ok(self) -> bool:
        return (
            not self.error
            and bool(self.sections)
            and not self.round2
            and not self.missing_refs
            and all(not c[0] for c in (self.outline_check, self.claims_check) if c)
        )


def _record(
    ficha: dict[str, Any], meta: dict[str, str], full_text: dict[str, str]
) -> dict[str, Any]:
    record = {
        "paper_id": ficha["paper_id"],
        "title": meta["title"] or ficha.get("title", ""),
        "year": meta["year"],
        **{f: ficha.get(f, NS) for f in CONTENT_FIELDS},
        "keywords": ficha.get("keywords", []),
    }
    if full_text:
        record["full_text_findings"] = full_text
    return record


def _roles(n: int) -> list[str]:
    return ["intro", *["body"] * (n - 2), "synthesis"]


def _loose(paragraphs: tuple[int, int]) -> tuple[int, int]:
    return 1, paragraphs[1] + 1


def _budget(roles: list[str]) -> list[tuple[tuple[int, int], int]]:
    """(párrafos, palabras) por sección para quedar en torno a 900 palabras.

    Párrafos según la Guía Práctica (paso 5): introducción 1–2, secciones
    principales 3–6 y síntesis 1–2.
    """
    body = max(1, roles.count("body"))
    per_body = max(180, (900 - 120 - 160) // body)
    words = {"intro": 120, "synthesis": 160, "body": per_body}
    return [(PARRAFOS[role], words[role]) for role in roles]


def draft_markdown(
    title: str, sections: list[dict[str, Any]], refs: list[str] | None = None
) -> str:
    lines = [f"# {title}", ""]
    for sec in sections:
        lines += [f"## {sec['title']}", ""]
        for para in sec["paragraphs"]:
            lines += [para, ""]
    if refs is not None:
        lines += ["## References", "", *refs, ""]
    return "\n".join(lines)


def corpus_warning(n: int) -> str:
    """Aviso si el corpus se sale de lo que recomienda la Guía Práctica (paso 0)."""
    if n < 4:
        return (
            f"solo {n} artículos: la guía recomienda {CORPUS[0]}–{CORPUS[1]} "
            "(4–5 para empezar); la comparación quedará muy limitada"
        )
    if n < CORPUS[0]:
        return (
            f"{n} artículos: válido para una primera versión, pero la guía "
            f"recomienda {CORPUS[0]}–{CORPUS[1]}"
        )
    if n > 15:
        return (
            f"{n} artículos: la guía recomienda {CORPUS[0]}–{CORPUS[1]} (máx. 15); "
            "con tantos, el borrador de 600–1200 palabras citará cada uno muy poco"
        )
    return ""


def outline_markdown(
    outline: dict[str, Any],
    objetivo: str = "",
    estructura: str = "",
    alcance: str = "",
) -> str:
    lines = [f"# {outline['title']}", ""]
    if objetivo:
        lines += [f"- **Objetivo:** {objetivo}"]
    if alcance:
        lines += [f"- **Alcance:** {alcance}"]
    if estructura:
        lines += [f"- **Principio de organización:** {ESTRUCTURAS[estructura]}"]
    if len(lines) > 2:
        lines.append("")
    for n, s in enumerate(outline["sections"], start=1):
        lines += [f"## {n}. {s['title']}", "", f"*Objetivo:* {s['objective']}", ""]
        lines += [f"- {b}" for b in s["bullets"]]
        lines += ["", f"Papers: {', '.join(s['papers']) or '—'}", ""]
    return "\n".join(lines)


def _verify(
    client: OllamaClient,
    s: SotaSummary,
    ids: list[str],
    unsupported: list[dict[str, Any]],
    prompt_path: Path,
) -> list[Issue]:
    title = s.outline["title"] if s.outline else ""
    draft = draft_markdown(title, s.sections)
    s.words = word_count("\n".join(p for sec in s.sections for p in sec["paragraphs"]))
    issues = code_issues(s.sections, set(ids), unsupported, s.words)
    titles = [sec["title"] for sec in s.sections]
    user = verifier_user(draft, ids, titles)
    _write(prompt_path, f"### SYSTEM\n{verifier_system()}\n\n### USER\n{user}\n")
    try:
        data = _chat_json(
            client_for_prompt(client, user), verifier_system(), user, VERIFIER_SCHEMA
        )
        for item in data.get("issues", []):
            issues.append(
                Issue(
                    _section_for(str(item.get("section", "")), titles),
                    str(item.get("type", "other")),
                    str(item.get("description", "")).strip(),
                    str(item.get("suggested_fix", "")).strip(),
                    "verificador LLM",
                )
            )
    except OllamaError as exc:
        issues.append(Issue("global", "other", f"el verificador LLM falló: {exc}"))
    return issues


def _draft_section(
    client: OllamaClient,
    s: SotaSummary,
    n: int,
    section: dict[str, Any],
    role: str,
    budget: tuple[tuple[int, int], int],
    records: dict[str, dict[str, Any]],
    claims: list[dict[str, Any]],
    ids: set[str],
    feedback: str = "",
) -> tuple[dict[str, Any] | None, Check]:
    papers = (
        list(records)
        if role != "body"
        else [p for p in section["papers"] if p in records]
    )
    subset = [records[p] for p in papers]
    supported = [c for c in claims if c["status"] == "SUPPORTED"]
    relevant = (
        supported
        if role != "body"
        else [c for c in supported if set(c["support"]) & set(papers)]
    )
    unsupported = [c for c in claims if c["status"] == "UNSUPPORTED"]
    # El número de párrafos se pide en el prompt; el esquema solo pone límites
    # amplios para no gastar reintentos en un párrafo de más o de menos.
    schema = section_schema(_loose(budget[0]))
    suffix = "_revision" if feedback else ""
    previous = ""
    if s.outline and n > 1:
        prev = s.outline["sections"][n - 2]
        previous = f"{prev['title']} ({prev['objective']})"
    return _ask_checked(
        client,
        s.run_dir / "prompts" / f"seccion_{n}{suffix}.txt",
        section_system(),
        lambda fb: _with_feedback(
            section_user(
                section,
                role,
                budget[0],
                budget[1],
                subset,
                relevant,
                unsupported,
                alcance=s.alcance,
                previous=previous,
            ),
            "\n".join(x for x in (feedback, fb) if x),
        ),
        schema,
        lambda d: validate_section(d, schema, role, ids),
        f"sección {n}",
    )


def sota(
    settings: Settings,
    input_path: Path,
    *,
    objetivo: str,
    estructura: str = "hibrido",
    alcance: str = "",
    fichas_dir: Path | None = None,
    metadata_path: Path | None = None,
    use_crossref: bool = True,
    entrega: Path | None = None,
    command: str = "",
    client: OllamaClient | None = None,
    session: requests.Session | None = None,
) -> SotaSummary:
    if estructura not in ESTRUCTURAS:
        raise ClassifyError(
            f"estructura desconocida {estructura!r}: {', '.join(ESTRUCTURAS)}"
        )
    if entrega is not None and entrega.exists() and any(entrega.iterdir()):
        raise ClassifyError(f"{entrega} ya existe y no está vacía; elige otro nombre")
    papers, df, questions, xlsx = load_corpus(input_path)
    if len(papers) < 2:
        raise ClassifyError("hacen falta al menos 2 artículos para comparar")
    ids = [p.paper_id for p in papers]
    old_fichas = reuse_fichas(fichas_dir)

    client = client or OllamaClient(settings)
    digest = client.model_digest()
    if digest is None:
        raise OllamaError(
            f"el modelo {settings.model} no está instalado: "
            f"ejecuta `ollama pull {settings.model}`"
        )
    run_dir = new_run_dir(settings.runs_dir, f"sota {xlsx.stem}")
    s = SotaSummary(run_dir, papers=len(papers), alcance=alcance)
    s.corpus_warning = corpus_warning(len(papers))
    if s.corpus_warning:
        logger.warning(s.corpus_warning)

    # 1. Metadatos reales
    if metadata_path is not None:
        meta_rows, s.metadata_warnings = read_metadata(metadata_path, ids)
    else:
        meta_rows, s.metadata_warnings = build_metadata(
            papers,
            use_crossref=use_crossref,
            email=settings.contact_email,
            session=session,
        )
    for w in s.metadata_warnings:
        logger.warning(w)
    (run_dir / "corpus").mkdir(parents=True, exist_ok=True)
    write_metadata(meta_rows, run_dir / "corpus" / "metadata.csv")
    meta = {m["paper_id"]: m for m in meta_rows}

    # 2. Fichas (+ respuestas sobre el texto completo)
    records: dict[str, dict[str, Any]] = {}
    for p, (_, row) in zip(papers, df.iterrows(), strict=True):
        ficha = _find_ficha(p, old_fichas)
        if ficha is not None:
            s.reused += 1
            ficha = {**ficha, "paper_id": p.paper_id}
        else:
            logger.info("Ficha de %s desde el abstract…", p.paper_id)
            result = extract_one(client, p, "English")
            ficha = result.ficha or {
                "paper_id": p.paper_id,
                **{f: NS for f in CONTENT_FIELDS},
                "keywords": [],
            }
        full = {
            q: _text(row.get(q))
            for q in questions
            if _text(row.get(q))
            and not _text(row.get(q)).startswith(("Error:", "SKIPPED"))
            and _text(row.get(q)) != NS
        }
        _write_json(
            run_dir / "corpus" / "fichas_json" / f"{p.paper_id}.json",
            {**ficha, "full_text_findings": full},
        )
        records[p.paper_id] = _record(ficha, meta[p.paper_id], full)
    all_records = list(records.values())

    # 3. Outline y claims
    logger.info("Outline…")
    s.outline, s.outline_check = _ask_checked(
        client,
        run_dir / "prompts" / "outline.txt",
        outline_system(),
        lambda fb: _with_feedback(
            outline_user(objetivo, estructura, all_records, alcance), fb
        ),
        OUTLINE_SCHEMA,
        lambda d: validate_outline(d, set(ids)),
        "outline",
    )
    if s.outline is None or s.outline_check[0]:
        s.error = "el outline no superó las comprobaciones"
        _finish(s, settings, digest, xlsx, objetivo, estructura, meta_rows, command)
        return s
    _write(
        run_dir / "drafting" / "outline.md",
        outline_markdown(s.outline, objetivo, estructura, alcance),
    )

    logger.info("Claims…")
    s.claims, s.claims_check = _ask_checked(
        client,
        run_dir / "prompts" / "claims.txt",
        claims_system(),
        lambda fb: _with_feedback(claims_user(all_records), fb),
        CLAIMS_SCHEMA,
        lambda d: validate_claims(d, set(ids)),
        "claims",
    )
    if s.claims is None or s.claims_check[0]:
        s.error = "los claims no superaron las comprobaciones"
        _finish(s, settings, digest, xlsx, objetivo, estructura, meta_rows, command)
        return s
    claims = [
        {
            "id": f"C{n:02d}",
            "text": c["text"],
            "support": [i for i in c["support"] if i in records],
            "status": c["status"],
            **({"note": c["note"]} if c.get("note") else {}),
        }
        for n, c in enumerate(s.claims["claims"], start=1)
    ]
    s.claims = {"claims": claims}
    _write_json(run_dir / "drafting" / "claims.json", s.claims)
    _write(
        run_dir / "qa" / "decisiones_estilo.md",
        decisiones_markdown(s, objetivo, estructura, all_records),
    )
    unsupported = [c for c in claims if c["status"] == "UNSUPPORTED"]

    # 4. Secciones
    outline_sections = s.outline["sections"]
    roles = _roles(len(outline_sections))
    budgets = _budget(roles)
    for n, (section, role, budget) in enumerate(
        zip(outline_sections, roles, budgets, strict=True), start=1
    ):
        logger.info("Sección %d/%d: %s", n, len(outline_sections), section["title"])
        data, check = _draft_section(
            client, s, n, section, role, budget, records, claims, set(ids)
        )
        paragraphs = (
            data["paragraphs"]
            if data and not schema_errors(data, section_schema(_loose(budget[0])))
            else []
        )
        s.sections.append(
            {
                "n": n,
                "title": section["title"],
                "role": role,
                "paragraphs": paragraphs,
                "check": check,
            }
        )

    # 5. Verificación, corrección y segunda verificación
    s.round1 = _verify(
        client, s, ids, unsupported, run_dir / "prompts" / "verificador_1.txt"
    )
    by_section: dict[str, list[Issue]] = {}
    for issue in s.round1:
        by_section.setdefault(issue.section, []).append(issue)
    for i, sec in enumerate(s.sections):
        found = by_section.get(sec["title"], [])
        if not found:
            continue
        feedback = "\n".join(
            f"- [{x.kind}] {x.description}" + (f" Fix: {x.fix}" if x.fix else "")
            for x in found
        )
        before = word_count(" ".join(sec["paragraphs"]))
        section = outline_sections[i]
        data, check = _draft_section(
            client,
            s,
            sec["n"],
            section,
            sec["role"],
            budgets[i],
            records,
            claims,
            set(ids),
            feedback,
        )
        if data is not None and not check[0]:
            sec["paragraphs"] = data["paragraphs"]
            sec["check"] = check
            after = word_count(" ".join(sec["paragraphs"]))
            s.corrections.append(
                f"«{sec['title']}»: redactada de nuevo para corregir {len(found)} "
                f"problema(s) ({before} → {after} palabras)."
            )
        else:
            s.corrections.append(
                f"«{sec['title']}»: la nueva redacción no pasó las comprobaciones "
                f"({'; '.join(check[0])}); se mantiene la anterior."
            )
    if s.corrections:
        s.round2 = _verify(
            client, s, ids, unsupported, run_dir / "prompts" / "verificador_2.txt"
        )
    else:
        s.round2 = []
    _finish(s, settings, digest, xlsx, objetivo, estructura, meta_rows, command)
    if entrega is not None:
        s.entrega = write_entrega(
            s, entrega, input_path, xlsx, objetivo, estructura, command
        )
    return s


def _issues_block(issues: list[Issue]) -> list[str]:
    """Formato de salida de la plantilla 7.4: Issues + Suggested fixes."""
    if not issues:
        return ["Sin problemas."]
    lines = ["### Issues", ""]
    lines += [
        f"- **{x.section}** · `{x.kind}` ({x.source}): {x.description}" for x in issues
    ]
    fixes = [x for x in issues if x.fix]
    if fixes:
        lines += ["", "### Suggested fixes (sin reescritura completa)", ""]
        lines += [f"- **{x.section}**: {x.fix}" for x in fixes]
    return lines


def issues_markdown(s: SotaSummary) -> str:
    lines = [
        "# Issues: verificación y correcciones",
        "",
        "Verificador = plantilla 7.4 de la Guía Operativa (LLM, no reescribe) + "
        "comprobaciones con código: citas a IDs que no existen, párrafos sin cita, "
        "claims UNSUPPORTED afirmados como hechos, párrafos por sección (guía: "
        "1–2 / 3–6 / 1–2), texto tipo catálogo y número de palabras "
        f"({PALABRAS[0]}–{PALABRAS[1]}).",
        "",
        "## Ronda 1: problemas detectados",
        "",
        *_issues_block(s.round1),
        "",
        "## Correcciones aplicadas",
        "",
        *([f"- {c}" for c in s.corrections] or ["Ninguna (no hubo problemas)."]),
        "",
        "## Ronda 2: problemas que quedan",
        "",
        *(
            _issues_block(s.round2)
            if s.corrections
            else ["No hizo falta una segunda ronda."]
        ),
        "",
    ]
    if s.metadata_warnings:
        lines += ["## Metadatos", "", *(f"- {w}" for w in s.metadata_warnings), ""]
    lines += [
        "## Revisión manual",
        "",
        "- [ ] He leído el borrador completo y las citas corresponden a lo que "
        "dice cada artículo.",
        "- [ ] *(añade aquí tus correcciones a mano, si las hiciste)*",
        "",
    ]
    return "\n".join(lines)


def decisiones_markdown(
    s: SotaSummary, objetivo: str, estructura: str, records: list[dict[str, Any]]
) -> str:
    """``qa/decisiones_estilo.md`` (Guía Operativa §8): reglas de redacción usadas."""
    counts: dict[str, int] = {}
    for r in records:
        for k in r.get("keywords", []):
            counts[k] = counts.get(k, 0) + 1
    terms = sorted(counts, key=lambda k: (-counts[k], k.lower()))[:12]
    lines = [
        "# Decisiones de estilo",
        "",
        f"- **Objetivo:** {objetivo}",
        *([f"- **Alcance:** {s.alcance}"] if s.alcance else []),
        f"- **Principio de organización:** {ESTRUCTURAS[estructura]}",
        "- **Idioma y tono:** inglés, académico neutro, sin relleno.",
        "- **Citas:** por ID `[Pxx]` en `borrador.md`; versión con citas APA "
        "(Autor, año) en `borrador_citas_APA.md`.",
        "- **Bibliografía:** APA 7, formateada con código desde `metadata.csv` "
        "(nunca por el modelo). Campos ausentes marcados `[MISSING: …]`.",
        "- **Longitud:** "
        f"{PALABRAS[0]}–{PALABRAS[1]} palabras; introducción 1–2 párrafos, "
        "secciones principales 3–6, síntesis 1–2.",
        "- **Claims UNSUPPORTED:** solo como pregunta abierta, nunca como afirmación.",
        "",
        "## Terminología (keywords normalizadas de las fichas)",
        "",
        *([f"- {k} ({counts[k]})" for k in terms] or ["- (sin keywords)"]),
        "",
    ]
    return "\n".join(lines)


def _finish(
    s: SotaSummary,
    settings: Settings,
    digest: str,
    xlsx: Path,
    objetivo: str,
    estructura: str,
    meta_rows: list[dict[str, str]],
    command: str,
) -> None:
    run_dir = s.run_dir
    meta = {m["paper_id"]: m for m in meta_rows}
    refs = [f"[{m['paper_id']}] {apa_reference(m)}" for m in meta_rows]
    _write(run_dir / "refs" / "references_APA.txt", "\n".join(refs) + "\n")
    if s.sections and s.outline:
        all_text = "\n".join(p for sec in s.sections for p in sec["paragraphs"])
        s.missing_refs = sorted(set(cited_ids(all_text)) - set(meta))
        s.words = word_count(all_text)
        _write(
            run_dir / "drafting" / "borrador_completo.md",
            draft_markdown(s.outline["title"], s.sections, refs),
        )
        apa = [
            {
                **sec,
                "paragraphs": [to_apa_citations(p, meta) for p in sec["paragraphs"]],
            }
            for sec in s.sections
        ]
        _write(
            run_dir / "drafting" / "borrador_citas_APA.md",
            draft_markdown(
                s.outline["title"],
                apa,
                [apa_reference(m) for m in sorted(meta_rows, key=apa_reference)],
            ),
        )
        for sec in s.sections:
            name = f"S{sec['n']}_{slugify(sec['title'], 30)}.md"
            _write(
                run_dir / "drafting" / "secciones" / name,
                f"## {sec['title']}\n\n" + "\n\n".join(sec["paragraphs"]) + "\n",
            )
    _write(run_dir / "qa" / "issues.md", issues_markdown(s))
    _write_json(
        run_dir / "meta.json",
        {
            "tool": f"biblio-llm {__version__}",
            "date": datetime.now().isoformat(timespec="seconds"),
            "command": command,
            "input": {"path": str(xlsx), "sha256": _sha256(xlsx)},
            "objective": objetivo,
            "scope": s.alcance,
            "structure": estructura,
            "model": settings.model,
            "model_digest": digest,
            "options": {
                "think": settings.think,
                "temperature": settings.temperature,
                "seed": settings.seed,
            },
            "papers": s.papers,
            "corpus_warning": s.corpus_warning,
            "fichas_reused": s.reused,
            "words": s.words,
            "issues_round1": len(s.round1),
            "issues_round2": len(s.round2),
            "missing_refs": s.missing_refs,
            "error": s.error,
        },
    )


# ------------------------------------------------------------------ entrega
def _final_issues(s: SotaSummary) -> list[Issue]:
    return s.round2 if s.corrections else s.round1


def entrega_readme(
    s: SotaSummary,
    name: str,
    objetivo: str,
    estructura: str,
    command: str,
    analysis: dict[str, Any],
) -> str:
    claims = (s.claims or {}).get("claims", [])
    supported = [c for c in claims if c["status"] == "SUPPORTED"]
    final = _final_issues(s)
    kinds = {x.kind for x in final}
    headings_ok = bool(s.outline) and [sec["title"] for sec in s.sections] == [
        x["title"] for x in s.outline["sections"]
    ]
    uncited = [x for x in final if x.source == "código" and "cita" in x.description]
    unsupported_used = [x for x in final if "UNSUPPORTED" in x.description]
    missing_meta = [w for w in s.metadata_warnings if "faltan" in w or "sin DOI" in w]
    paragraphs_ok = not [x for x in final if "párrafos (la guía" in x.description]
    steps = analysis.get("filter_steps") or []
    corpus = f"- **Corpus:** {s.papers} artículos que cumplen `discriminador.txt`"
    if steps:
        corpus += " (" + " → ".join(f"{c}: {n}" for c, n in steps) + ")"
    lines = [
        f"# Módulo 5 — Entrega {name}",
        "",
        "## Contexto",
        "",
        f"- **Objetivo del estado del arte:** {objetivo}",
        *([f"- **Alcance:** {s.alcance}"] if s.alcance else []),
        f"- **Principio de organización:** {ESTRUCTURAS[estructura]}",
        corpus + ".",
        f"- **Modelo:** `{analysis.get('model', '')}` en local con Ollama "
        "(temperature 0, seed 42).",
        f"- **Borrador:** {s.words} palabras, {len(s.sections)} secciones, "
        f"{len(claims)} claims ({len(supported)} SUPPORTED).",
        "",
        "## Cómo se ejecutó",
        "",
        "Con la herramienta `biblio-llm` (equivale a `resumir_articulos_ollama.py` "
        "para la fase A y a las plantillas 7.1–7.5 para la fase B):",
        "",
        "```bash",
        analysis.get("command") or "biblio-llm analyze …",
        command or "biblio-llm sota …",
        "```",
        "",
        "1. **Fase A** (`analyze`): filtro con `discriminador.txt` sobre la salida "
        "del Módulo 4; PDF de cada artículo (primeras "
        f"{analysis.get('max_pages', 10)} páginas, "
        f"máx. {analysis.get('max_chars', 15000)} caracteres) y preguntas abiertas "
        "de `clasificador_articulo.txt` → `articulos_clasificacion_final.xlsx`.",
        "2. **Metadatos** (paso 1): consultados en Crossref por DOI; nunca "
        "generados por el modelo → `metadata.csv`.",
        f"3. **Fichas** (paso 2): {s.reused} reutilizadas del Módulo 4, el resto "
        "extraídas del abstract; enriquecidas con las respuestas sobre el texto "
        "completo.",
        "4. **Outline (7.1) → claims (7.2) → secciones (7.3)**: salidas forzadas "
        "por JSON Schema y comprobadas con código (IDs existentes, una cita por "
        "párrafo, párrafos por sección).",
        "5. **Verificación (7.4)** + nueva redacción de las secciones con "
        "problemas + segunda verificación → `issues.md`.",
        "6. **Bibliografía APA (7.5)** formateada con código desde `metadata.csv`: "
        "no puede inventar datos. En el borrador las citas van por ID `[Pxx]`.",
        "",
        "## Checklist (comprobado automáticamente)",
        "",
        _check_item(
            headings_ok, "La estructura (outline) coincide con el borrador final."
        ),
        _check_item(not uncited, "Cada claim importante está soportado por IDs [Pxx]."),
        _check_item(
            not unsupported_used,
            "Ningún claim UNSUPPORTED se coló como afirmación fuerte.",
        ),
        _check_item(
            not s.missing_refs, "Todos los IDs citados aparecen en la bibliografía."
        ),
        _check_item(
            not missing_meta,
            "La bibliografía se generó desde metadatos reales, sin inventar"
            + (" (hay campos marcados [MISSING])." if missing_meta else "."),
        ),
        _check_item(
            "catalog" not in kinds,
            "El texto compara enfoques; no es un párrafo por paper.",
        ),
        _check_item(
            "missing_transition" not in kinds,
            "Transiciones y mini-conclusiones por sección (según el verificador).",
        ),
        _check_item(
            paragraphs_ok,
            "Introducción 1–2 párrafos, secciones principales 3–6, síntesis 1–2.",
        ),
        _check_item(
            None,
            "Hay síntesis final con patrones y al menos 1–2 vacíos razonables "
            "(revisa la última sección).",
        ),
        _check_item(
            PALABRAS[0] <= s.words <= PALABRAS[1],
            f"Longitud {PALABRAS[0]}–{PALABRAS[1]} palabras ({s.words}).",
        ),
    ]
    warnings = [*([s.corpus_warning] if s.corpus_warning else []), *s.metadata_warnings]
    if warnings:
        lines += ["", "## Avisos", "", *(f"- {w}" for w in warnings)]
    lines += [
        "",
        "## Rúbrica (dónde se ve cada punto)",
        "",
        "| Puntos | Criterio | Archivo |",
        "|---|---|---|",
        "| 2 | Estructura clara y comparativa | `outline.md` |",
        "| 3 | Claims respaldados, citas por ID correctas | `claims.json`, "
        "`borrador.md` |",
        "| 2 | Coherencia: transiciones, mini-conclusiones, sin catálogo | "
        "`borrador.md` |",
        "| 2 | Bibliografía desde metadatos y consistente con las citas | "
        "`metadata.csv`, `references_APA.txt` |",
        "| 1 | Proceso documentado | `issues.md`, este README |",
        "",
        "## Decisiones",
        "",
        f"- Estructura {estructura}: *(explica aquí por qué)*.",
        "- Bibliografía en APA 7. Los títulos se mantienen como en Crossref (no se "
        "fuerza *sentence case* para no romper nombres propios ni siglas).",
        "- *(añade aquí otras decisiones o correcciones manuales)*",
        "",
        "## Empaquetar",
        "",
        "```bash",
        f"zip -r {name}.zip {name}",
        "```",
    ]
    return "\n".join(lines) + "\n"


ENTREGA = {
    "metadata.csv": "corpus/metadata.csv",
    "outline.md": "drafting/outline.md",
    "claims.json": "drafting/claims.json",
    "borrador.md": "drafting/borrador_completo.md",
    "references_APA.txt": "refs/references_APA.txt",
    "issues.md": "qa/issues.md",
}


def write_entrega(
    s: SotaSummary,
    dest: Path,
    input_path: Path,
    xlsx: Path,
    objetivo: str,
    estructura: str,
    command: str,
) -> Path:
    """Copia lo que pide la Guía Práctica del M5 (§12) con sus nombres exactos."""
    analysis_dir = input_path if input_path.is_dir() else input_path.parent
    meta_file = analysis_dir / "meta.json"
    analysis = (
        json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}
    )
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("discriminador.txt", "clasificador_articulo.txt"):
        if (analysis_dir / name).is_file():
            shutil.copy2(analysis_dir / name, dest / name)
        else:
            logger.warning("Entrega: falta %s", name)
    shutil.copy2(xlsx, dest / ANALYSIS_XLSX)
    for name, rel in ENTREGA.items():
        if (s.run_dir / rel).is_file():
            shutil.copy2(s.run_dir / rel, dest / name)
        else:
            logger.warning("Entrega: falta %s", name)
    _write(
        dest / "README.md",
        entrega_readme(s, dest.name, objetivo, estructura, command, analysis),
    )
    return dest


# ----------------------------------------------------------------------- CLI
def add_parser(sub: Any) -> None:
    """Registra el subcomando ``sota`` en la CLI."""
    e = sub.add_parser(
        "sota", help="M5 fase B: outline, claims, borrador, verificación y APA"
    )
    e.add_argument("input", type=Path, help="carpeta del run de analyze (o su Excel)")
    e.add_argument(
        "--objetivo", required=True, help="objetivo del estado del arte (1 frase)"
    )
    e.add_argument("--estructura", choices=list(ESTRUCTURAS), default="hibrido")
    e.add_argument(
        "--alcance",
        default="",
        help="qué entra y qué no (subtema, periodo, tipo de fuente)",
    )
    e.add_argument("--fichas", type=Path, help="fichas del Módulo 4 para reutilizar")
    e.add_argument(
        "--metadata",
        type=Path,
        help="metadata.csv revisado a mano (no consulta Crossref)",
    )
    e.add_argument(
        "--sin-crossref",
        dest="crossref",
        action="store_false",
        help="no consultar Crossref",
    )
    e.add_argument(
        "--entrega", type=Path, metavar="CARPETA", help="p. ej. M5_entrega_LuceroEric"
    )
    think = e.add_mutually_exclusive_group()
    think.add_argument("--think", dest="think", action="store_true", default=None)
    think.add_argument("--no-think", dest="think", action="store_false")


def run_cli(args: Any, settings: Settings) -> int:
    """Ejecuta ``biblio-llm sota``; devuelve el código de salida."""
    if args.think is not None:
        settings = settings.model_copy(update={"think": args.think})
    try:
        s = sota(
            settings,
            args.input,
            objetivo=args.objetivo,
            estructura=args.estructura,
            alcance=args.alcance,
            fichas_dir=args.fichas,
            metadata_path=args.metadata,
            use_crossref=args.crossref,
            entrega=args.entrega,
            command="biblio-llm " + shlex.join(sys.argv[1:]),
        )
    except (ClassifyError, OllamaError) as exc:
        print(f"✗ {exc}")
        return 2
    print(f"\nArtículos: {s.papers} (fichas reutilizadas del M4: {s.reused})")
    if s.corpus_warning:
        print(f"  ⚠ {s.corpus_warning}")
    for w in s.metadata_warnings:
        print(f"  ⚠ {w}")
    for name, check in (("Outline", s.outline_check), ("Claims", s.claims_check)):
        if check is not None:
            print(f"{name}: {_status_line(*check)}")
    if s.error:
        print(f"✗ {s.error}")
    else:
        print(f"Borrador: {s.words} palabras en {len(s.sections)} secciones")
        print(
            f"Verificación: ronda 1 {len(s.round1)} problemas · "
            f"correcciones {len(s.corrections)} · quedan {len(s.round2)}"
        )
        if s.missing_refs:
            print(f"✗ IDs citados sin referencia: {', '.join(s.missing_refs)}")
    print(f"\nResultado en {s.run_dir} (detalle en qa/issues.md)")
    if s.entrega:
        print(f"Entrega en {s.entrega}")
    return 0 if s.ok else 1
