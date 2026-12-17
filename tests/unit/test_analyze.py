import argparse
import json

import pandas as pd
import pymupdf
import pytest
import responses

from biblio_llm import analyze as an
from biblio_llm.classify import ClassifyError
from biblio_llm.config import Settings

URL = "http://ollama.test"
Q1 = "Does the paper use a genetic algorithm?"
Q2 = "Is it applied in hospitals?"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(_env_file=None, ollama_url=URL, runs_dir=tmp_path / "runs")  # type: ignore[call-arg]


def make_pdf(path, text, title=""):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 72), text, fontsize=10)
    if title:
        doc.set_metadata({"title": title})
    doc.save(path)
    doc.close()


def corpus(tmp_path):
    xlsx = tmp_path / "articulos_clasificado_abstract.xlsx"
    pd.DataFrame(
        {
            "Title": [
                "Hybrid genetic algorithm for nurse rostering",
                "Tabu search for operating room scheduling problems",
                "Simulated annealing shift assignment",
                "Exact methods for timetabling",
                "Not relevant at all",
            ],
            "Abstract": ["a", "b", "c", "d", "e"],
            "DOI": ["10.1000/ga", "", "", "", ""],
            Q1: ["YES - GA", "yes", "YES", "YES - x", "NO - none"],
            Q2: ["YES", "YES - OR", "YES", "YES", "YES"],
        }
    ).to_excel(xlsx, index=False)
    pdfs = tmp_path / "pdfs"
    pdfs.mkdir()
    make_pdf(pdfs / "smith2021.pdf", "Some text. https://doi.org/10.1000/GA. More text")
    make_pdf(
        pdfs / "x.pdf",
        "Tabu search for operating room scheduling problems\nBody text here.",
    )
    make_pdf(pdfs / "Simulated_annealing_shift_assignment.pdf", "")  # sin texto
    make_pdf(pdfs / "otro.pdf", "Something unrelated")
    (pdfs / "roto.pdf").write_bytes(b"not a pdf")
    disc = tmp_path / "discriminador.txt"
    disc.write_text(f"# criterios\n{Q1}=YES\n{Q2}=YES\n", encoding="utf-8")
    qs = tmp_path / "clasificador_articulo.txt"
    qs.write_text("What dataset is used?\nWhat is the main result?\n", encoding="utf-8")
    return xlsx, disc, qs, pdfs


def fake_ollama(mock, log):
    mock.get(
        f"{URL}/api/tags",
        json={"models": [{"name": "deepseek-r1:14b", "digest": "abc123def4567890"}]},
    )

    def chat(request):
        body = json.loads(request.body)
        log.append(body)
        user = body["messages"][1]["content"]
        answer = (
            "not_specified" if "result" in user.split("\n")[0] else "  A  dataset. "
        )
        content = json.dumps({"answer": answer})
        return 200, {}, json.dumps({"message": {"content": content}})

    mock.add_callback(responses.POST, f"{URL}/api/chat", callback=chat)


def test_discriminator(tmp_path) -> None:
    path = tmp_path / "d.txt"
    path.write_text("Q=a?=YES\n\n# c\n", encoding="utf-8")
    [c] = an.load_discriminator(path)
    assert (c.column, c.value) == ("Q=a?", "YES")
    df = pd.DataFrame({"Q=a?": ["YES - x", "no", "Yes"]})
    out, steps = an.apply_discriminator(df, [c])
    assert len(out) == 2 and steps == [("Q=a?=YES", 2)]
    # si un criterio deja 0 filas, los siguientes no dan "columna inexistente"
    two = [c, an.Criterion("Q=a?", "NO")]
    out, steps = an.apply_discriminator(pd.DataFrame({"Q=a?": ["NO"]}), two)
    assert out.empty and steps == [("Q=a?=YES", 0), ("Q=a?=NO", 0)]
    with pytest.raises(ClassifyError, match=r"Querías decir 'Q=a\?'"):
        an.apply_discriminator(df, [an.Criterion("Q=a", "YES")])
    path.write_text("sin igual\n", encoding="utf-8")
    with pytest.raises(ClassifyError, match="línea 1"):
        an.load_discriminator(path)


def test_full_run(settings, tmp_path) -> None:
    xlsx, disc, qs, pdfs = corpus(tmp_path)
    log: list = []
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        fake_ollama(mock, log)
        s = an.analyze(settings, xlsx, disc, qs, pdfs, command="biblio-llm analyze x")
    assert s.total == 5 and s.steps[-1][1] == 4
    m = s.matches
    assert (m["P01"]["pdf"], m["P01"]["match"]) == ("smith2021.pdf", "doi")
    assert (m["P02"]["pdf"], m["P02"]["match"]) == ("x.pdf", "título")
    assert m["P03"]["match"].startswith("nombre")
    assert m["P04"]["pdf"] == ""
    assert s.unused_pdfs == ["otro.pdf", "roto.pdf"]
    assert not s.ok
    # 2 artículos con texto × 2 preguntas
    assert len(log) == 4
    out = pd.read_excel(s.output)
    assert list(out.columns[:2]) == ["paper_id", "pdf"]
    assert out["What dataset is used?"].tolist() == [
        "A dataset.",
        "A dataset.",
        "SKIPPED - PDF sin texto (¿escaneado?)",
        "SKIPPED - sin PDF",
    ]
    assert out["What is the main result?"][0] == "not_specified"
    csv_out = pd.read_csv(s.run_dir / an.CSV_NAME, encoding="utf-8-sig")
    assert csv_out.equals(out)
    meta = json.loads((s.run_dir / "meta.json").read_text())
    assert meta["command"] == "biblio-llm analyze x"
    assert meta["counts"]["What is the main result?"]["not_specified"] == 2
    assert (s.run_dir / "textos" / "P01.txt").is_file()
    assert (s.run_dir / "discriminador.txt").read_text() == disc.read_text()


def test_no_article_passes(settings, tmp_path) -> None:
    xlsx, _, qs, pdfs = corpus(tmp_path)
    disc = tmp_path / "d.txt"
    disc.write_text(f"{Q1}=MAYBE\n", encoding="utf-8")
    with pytest.raises(ClassifyError, match="ningún artículo"):
        an.analyze(settings, xlsx, disc, qs, pdfs)


def test_cli(settings, tmp_path, capsys) -> None:
    xlsx, disc, qs, pdfs = corpus(tmp_path)
    args = argparse.Namespace(
        input=xlsx,
        pdfs=pdfs,
        discriminador=disc,
        preguntas=qs,
        max_pages=10,
        max_chars=15000,
        limit=2,
        think=False,
    )
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        fake_ollama(mock, [])
        code = an.run_cli(args, settings)
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Con PDF: 2/2" in out


def test_empty_pdf_folder_lists_missing_without_llm(settings, tmp_path, capsys) -> None:
    xlsx, disc, qs, _ = corpus(tmp_path)
    empty = tmp_path / "vacia"
    empty.mkdir()
    args = argparse.Namespace(
        input=xlsx,
        pdfs=empty,
        discriminador=disc,
        preguntas=qs,
        max_pages=10,
        max_chars=15000,
        limit=None,
        think=None,
    )
    log: list = []
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        fake_ollama(mock, log)
        code = an.run_cli(args, settings)
    out = capsys.readouterr().out
    assert log == []  # ninguna pregunta al modelo
    assert code == 1 and "Con PDF: 0/4" in out
    assert "✗ P01 sin PDF: Hybrid genetic algorithm for nurse rostering" in out
