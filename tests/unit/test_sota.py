import argparse
import json

import pandas as pd
import pytest
import responses

from biblio_llm import sota as so
from biblio_llm.classify import ClassifyError
from biblio_llm.config import Settings

URL = "http://ollama.test"
Q = "What dataset is used?"
IDS = ["P01", "P02", "P03"]

FICHA = {
    "problem": "Nurse rostering.",
    "contribution": "A hybrid method.",
    "method": "Genetic algorithm.",
    "data_setup": "Hospital data.",
    "results": "Less overtime.",
    "limitations": "",
    "keywords": ["nurse rostering"],
}
OUTLINE = {
    "title": "Nurse rostering: a review",
    "sections": [
        {
            "title": "Introduction",
            "objective": "o",
            "bullets": ["a", "b"],
            "papers": IDS,
        },
        {
            "title": "Metaheuristics",
            "objective": "o",
            "bullets": ["a", "b"],
            "papers": ["P01", "P02"],
        },
        {
            "title": "Exact methods",
            "objective": "o",
            "bullets": ["a", "b"],
            "papers": ["P02", "P03"],
        },
        {"title": "Synthesis", "objective": "o", "bullets": ["a", "b"], "papers": IDS},
    ],
}
CLAIMS = {
    "claims": [
        {"text": f"Claim {i}.", "support": ["P01"], "status": "SUPPORTED", "note": ""}
        for i in range(7)
    ]
    + [
        {
            "text": "Deep learning outperforms every metaheuristic in hospitals.",
            "support": [],
            "status": "UNSUPPORTED",
            "note": "no paper tests it",
        }
    ]
}
FILLER = " ".join(["word"] * 85)


def paragraph(cite="[P01, P02]"):
    return f"Approaches differ {cite}. {FILLER}."


def crossref_message(title):
    return {
        "message": {
            "title": [title],
            "author": [
                {"family": "Pérez", "given": "Ana María"},
                {"family": "Li", "given": "Jean-Paul"},
                {"name": "WHO Consortium"},
            ],
            "issued": {"date-parts": [[2022, 5]]},
            "container-title": ["Journal of Scheduling"],
            "volume": "12",
            "issue": "3",
            "page": "100-120",
        }
    }


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        ollama_url=URL,
        runs_dir=tmp_path / "runs",
        contact_email=None,
    )


def analysis_run(tmp_path, n=3):
    run = tmp_path / "analisis"
    run.mkdir()
    pd.DataFrame(
        {
            "paper_id": IDS[:n],
            "pdf": ["a.pdf"] * n,
            "Title": [f"Nurse rostering paper number {i}" for i in range(n)],
            "Abstract": [f"Abstract {i}" for i in range(n)],
            "Year": [2020, 2021, 2022][:n],
            "DOI": ["10.1000/a", "", "10.1000/c"][:n],
            Q: ["Real hospital data.", "SKIPPED - sin PDF", "not_specified"][:n],
        }
    ).to_excel(run / so.ANALYSIS_XLSX, index=False)
    (run / "clasificador_articulo.txt").write_text(Q + "\n", encoding="utf-8")
    (run / "discriminador.txt").write_text("X=YES\n", encoding="utf-8")
    (run / "meta.json").write_text(
        json.dumps(
            {
                "command": "biblio-llm analyze in.xlsx --pdfs pdfs",
                "model": "deepseek-r1:14b",
                "filter_steps": [["X=YES", 3]],
            }
        )
    )
    return run


def fake_services(mock, log, sections=None, issues=None, crossref_title=None):
    mock.get(
        f"{URL}/api/tags",
        json={"models": [{"name": "deepseek-r1:14b", "digest": "abc123def4567890"}]},
    )
    for doi, i in (("10.1000/a", 0), ("10.1000/c", 2)):
        title = crossref_title or f"Nurse rostering paper number {i}"
        mock.get(so.CROSSREF + doi, json=crossref_message(title))
    issues = list(issues or [])

    def chat(request):
        body = json.loads(request.body)
        log.append(body)
        system = body["messages"][0]["content"]
        user = body["messages"][1]["content"]
        if system.startswith("You are an assistant that extracts"):
            content = FICHA
        elif system.startswith("You build the outline"):
            content = OUTLINE
        elif system.startswith("You build a ledger"):
            content = CLAIMS
        elif system.startswith("You write ONE section"):
            title = user.split("- section title: ")[1].split("\n")[0]
            if sections and title in sections:
                content = sections[title](user)
            else:
                body = "COMPARATIVE section" in user
                paras = [paragraph(), paragraph("[P03]")]
                content = {"paragraphs": paras + ([paragraph("[P02]")] if body else [])}
        else:  # verificador
            content = {"issues": issues.pop(0) if issues else []}
        return 200, {}, json.dumps({"message": {"content": json.dumps(content)}})

    mock.add_callback(responses.POST, f"{URL}/api/chat", callback=chat)


def test_apa() -> None:
    m = {
        "paper_id": "P01",
        "authors": "Pérez, A. M.; Li, J.-P.; WHO Consortium",
        "year": "2022",
        "title": "A title.",
        "venue": "Journal",
        "volume": "12",
        "issue": "3",
        "pages": "100-120",
        "doi": "10.1/x",
        "url": "",
    }
    assert so.apa_reference(m) == (
        "Pérez, A. M., Li, J.-P., & WHO Consortium (2022). A title. "
        "*Journal*, *12*(3), 100–120. https://doi.org/10.1/x"
    )
    assert so.apa_in_text(m) == "Pérez et al., 2022"
    empty = dict.fromkeys(m, "") | {"paper_id": "P02", "url": "http://u"}
    assert so.apa_reference(empty) == (
        "[MISSING: authors] (n.d.). [MISSING: title]. [MISSING: venue]. http://u"
    )
    meta = {"P01": m, "P02": empty | {"authors": "Solo, B.", "year": "2020"}}
    assert so.to_apa_citations("x [P01; P02].", meta) == (
        "x (Pérez et al., 2022; Solo, 2020)."
    )
    assert so._given_initials("Ana María") == "A. M."


def test_validators() -> None:
    ids = set(IDS)
    bad = json.loads(json.dumps(OUTLINE))
    bad["sections"][1]["papers"] = ["P09"]
    problems, warnings = so.validate_outline(bad, ids)
    assert problems == ["sección 2 ('Metaheuristics'): P09 no existen"]
    assert any("menos de 2" in w for w in warnings)
    claims = json.loads(json.dumps(CLAIMS))
    claims["claims"][0]["support"] = []
    assert so.validate_claims(claims, ids)[0] == [
        "claim 1: SUPPORTED sin artículos de soporte"
    ]
    schema = so.section_schema((1, 3))
    data = {"paragraphs": ["No citation.", "Bare P01 id.", "Bad [P07]."]}
    problems, _ = so.validate_section(data, schema, "body", ids)
    assert problems == [
        "párrafo 1: no tiene ninguna cita [Pxx]",
        "párrafo 2: cita P01 sin corchetes; usa [P01]",
        "párrafo 3: cita P07, que no existen",
    ]
    assert (
        so.validate_section({"paragraphs": ["Intro."]}, schema, "intro", ids)[0] == []
    )
    assert so.word_count("Two words [P01, P02].") == 2


def test_full_pipeline_with_correction(settings, tmp_path) -> None:
    run = analysis_run(tmp_path)
    log: list = []
    issue = {
        "type": "redundancy",
        "section": "metaheuristics",  # se asocia a la sección por parecido
        "description": "Repeats the same idea.",
        "suggested_fix": "Merge sentences.",
    }
    entrega = tmp_path / "M5_entrega"
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        fake_services(mock, log, issues=[[issue], []])
        s = so.sota(
            settings,
            run,
            objetivo="Review nurse rostering methods.",
            alcance="Hospitals, 2015–2025, peer-reviewed only.",
            entrega=entrega,
            command="biblio-llm sota x",
        )
    assert s.ok, so.issues_markdown(s)
    assert s.round1[0].section == "Metaheuristics" and s.round2 == []
    assert len(s.corrections) == 1 and "Metaheuristics" in s.corrections[0]
    # 3 fichas + outline + claims + 4 secciones + verif + 1 corrección + verif
    assert len(log) == 12
    r = s.run_dir
    prompts = [b["messages"][1]["content"] for b in log]
    outline_prompt = next(u for u in prompts if "Build an outline" in u)
    assert "scope (what is in and out): Hospitals, 2015–2025" in outline_prompt
    body_prompt = next(u for u in prompts if "section title: Metaheuristics" in u)
    assert "Write 3–6 paragraphs" in body_prompt
    assert "- previous section: Introduction (o)" in body_prompt
    assert "transition sentence" in body_prompt
    outline_md = (r / "drafting" / "outline.md").read_text()
    assert "**Principio de organización:** hybrid" in outline_md
    assert "**Alcance:** Hospitals" in outline_md
    secciones = sorted(x.name for x in (r / "drafting" / "secciones").iterdir())
    assert secciones[:2] == ["S1_introduction.md", "S2_metaheuristics.md"]
    estilo = (r / "qa" / "decisiones_estilo.md").read_text()
    assert "- nurse rostering (3)" in estilo
    claims = json.loads((r / "drafting" / "claims.json").read_text())["claims"]
    assert claims[0]["id"] == "C01" and claims[-1]["status"] == "UNSUPPORTED"
    ficha = json.loads((r / "corpus" / "fichas_json" / "P01.json").read_text())
    assert ficha["full_text_findings"] == {Q: "Real hospital data."}
    p2 = json.loads((r / "corpus" / "fichas_json" / "P02.json").read_text())
    assert p2["full_text_findings"] == {}
    draft = (r / "drafting" / "borrador_completo.md").read_text()
    assert draft.startswith("# Nurse rostering: a review")
    assert "## Exact methods" in draft and "## References" in draft
    assert "[P01] Pérez, A. M., Li, J.-P., & WHO Consortium (2022)." in draft
    assert PALABRAS_OK(s.words)
    apa = (r / "drafting" / "borrador_citas_APA.md").read_text()
    assert "(Pérez et al., 2022; Nurse rostering paper number 1, 2021)" in apa
    refs = (r / "refs" / "references_APA.txt").read_text().splitlines()
    assert refs[1].startswith("[P02] [MISSING: authors] (2021)")
    issues = (r / "qa" / "issues.md").read_text()
    assert "Repeats the same idea." in issues and "P02: sin DOI" in issues
    assert "### Issues" in issues and "### Suggested fixes" in issues
    meta = json.loads((r / "meta.json").read_text())
    assert meta["command"] == "biblio-llm sota x" and meta["issues_round2"] == 0
    names = sorted(p.name for p in entrega.iterdir())
    assert names == sorted(
        [
            "README.md",
            "discriminador.txt",
            "clasificador_articulo.txt",
            so.ANALYSIS_XLSX,
            "metadata.csv",
            "outline.md",
            "claims.json",
            "borrador.md",
            "references_APA.txt",
            "issues.md",
        ]
    )
    readme = (entrega / "README.md").read_text()
    assert "biblio-llm analyze in.xlsx --pdfs pdfs" in readme
    assert "- [x] Todos los IDs citados aparecen en la bibliografía." in readme
    assert "- [ ] La bibliografía se generó desde metadatos reales" in readme
    assert "- [x] El texto compara enfoques; no es un párrafo por paper." in readme
    assert "- [x] Introducción 1–2 párrafos, secciones principales 3–6" in readme
    assert "**Alcance:** Hospitals" in readme
    assert "solo 3 artículos" in readme  # aviso de corpus pequeño
    assert "zip -r M5_entrega.zip M5_entrega" in readme
    with pytest.raises(ClassifyError, match="no está vacía"):
        so.sota(settings, run, objetivo="o", entrega=entrega)


def PALABRAS_OK(n):
    return so.PALABRAS[0] <= n <= so.PALABRAS[1]


def test_unsupported_claim_and_reused_fichas(settings, tmp_path) -> None:
    run = analysis_run(tmp_path)
    fichas = tmp_path / "fichas"
    fichas.mkdir()
    (fichas / "P07.json").write_text(
        json.dumps(
            {"paper_id": "P07", "title": "x", "source": {"doi": "10.1000/C"}, **FICHA}
        )
    )
    leak = "Deep learning outperforms every metaheuristic in hospitals [P01]."

    def synthesis(user):
        return {"paragraphs": [paragraph(), leak]}

    log: list = []
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        fake_services(
            mock, log, sections={"Synthesis": synthesis}, crossref_title="Other thing"
        )
        s = so.sota(settings, run, objetivo="o", fichas_dir=fichas)
    assert s.reused == 1
    assert (
        sum(b["messages"][0]["content"].startswith("You are an assistant") for b in log)
        == 2
    )
    assert any("no coincide" in w for w in s.metadata_warnings)
    leaks = [x for x in s.round2 if "UNSUPPORTED C08" in x.description]
    assert leaks and leaks[0].section == "Synthesis"
    assert not s.ok
    reused = json.loads((s.run_dir / "corpus" / "fichas_json" / "P03.json").read_text())
    assert reused["paper_id"] == "P03"


def test_manual_metadata_and_cli(settings, tmp_path, capsys) -> None:
    run = analysis_run(tmp_path)
    meta = tmp_path / "metadata.csv"
    rows = "\n".join(f"{i};Doe, J.;2020;T {i};Venue;;;;;" for i in IDS)
    meta.write_text(
        ";".join(so.METADATA_COLUMNS) + "\n" + rows + "\n", encoding="utf-8"
    )
    args = argparse.Namespace(
        input=run / so.ANALYSIS_XLSX,
        objetivo="o",
        estructura="tematico",
        alcance="",
        fichas=None,
        metadata=meta,
        crossref=True,
        entrega=None,
        think=False,
    )
    log: list = []
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        fake_services(mock, log)
        code = so.run_cli(args, settings)
        crossref_calls = [c for c in mock.calls if "crossref" in c.request.url]
    out = capsys.readouterr().out
    assert code == 0, out
    assert crossref_calls == []
    assert "Verificación: ronda 1 0 problemas" in out
    meta.write_text(
        ";".join(so.METADATA_COLUMNS) + "\nP01;;;;;;;;;\n", encoding="utf-8"
    )
    with pytest.raises(ClassifyError, match="no tiene filas para P02, P03"):
        so.read_metadata(meta, IDS)


def test_needs_two_papers(settings, tmp_path) -> None:
    run = analysis_run(tmp_path, n=1)
    with pytest.raises(ClassifyError, match="al menos 2"):
        so.sota(settings, run, objetivo="o")


def test_catalog_paragraphs_and_corpus() -> None:
    assert so.is_catalog(["A [P01].", "B [P02].", "C [P03]."])
    assert not so.is_catalog(["A [P01, P02].", "B [P03]."])
    assert not so.is_catalog(["A [P01].", "B [P01]."])  # mismo artículo
    assert not so.is_catalog(["A [P01]."])
    sections = [
        {"title": "Intro", "role": "intro", "paragraphs": ["x [P01]."]},
        {
            "title": "Body",
            "role": "body",
            "paragraphs": ["A [P01].", "B [P02].", "C [P03]."],
        },
        {"title": "Short", "role": "body", "paragraphs": ["A [P01, P02]."]},
    ]
    issues = so.code_issues(sections, set(IDS), [], 800)
    assert [(x.section, x.kind) for x in issues] == [
        ("Body", "catalog"),
        ("Short", "other"),
    ]
    assert "tiene 1 párrafos (la guía pide 3–6" in issues[1].description
    assert "solo 3" in so.corpus_warning(3)
    assert "primera versión" in so.corpus_warning(5)
    assert so.corpus_warning(8) == ""
    assert "máx. 15" in so.corpus_warning(16)
