
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth
from backend.app.corpus import Corpus, citations, describe, parse
from backend.app.corpus_build import build
from backend.app.main import create_app
from backend.app.store import MAIN

LGPD = "lex:federal:leis-ordinarias:2018:lei-13709-2018-08-14"
AMENDING = "lex:federal:leis-ordinarias:2019:lei-13853-2019-07-08"
SP_CITING = "lex:estaduais:SP:leis-ordinarias:2020:lei-100-2020-02-01"
SP_CITED = "lex:estaduais:SP:leis-ordinarias:2019:lei-50-2019-01-01"
FEDERAL_50 = "lex:federal:leis-ordinarias:1950:lei-50-1950-01-01"


def norm(title, number, day, ementa, body, uf=None):
    header = [f'titulo: "{title}"', *([f'uf: "{uf}"'] if uf else []), 'tipo: "Lei Ordinária"',
              f'numero: "{number}"', f"data: {day}", f'ementa: "{ementa}"', "revogada: false",
              'versao_texto: "compilada"', 'fonte: "https://example.invalid/norma"', "baixado_em: 2026-10-13"]
    return "---\n" + "\n".join(header) + f"\n---\n# {title}\n\n{body}\n"


FILES = {
    "constituicao.md": "# Constituição\n\n**Art. 1º** A República Federativa do Brasil.\n",
    "federal/leis-ordinarias/2018/lei-13709-2018-08-14.md": norm(
        "Lei nº 13.709 de 14/08/2018", "13709", "2018-08-14", "Lei Geral de Proteção de Dados Pessoais (LGPD).",
        "**Art. 1º** Esta Lei dispõe sobre o tratamento de dados pessoais, nos termos da Constituição Federal.\n\n"
        "**Art. 55-A** Fica criada a ANPD. *(Artigo com redação dada pela Lei nº 13.853, de 8/7/2019)*\n"),
    "federal/leis-ordinarias/2019/lei-13853-2019-07-08.md": norm(
        "Lei nº 13.853 de 08/07/2019", "13853", "2019-07-08", "Altera a Lei nº 13.709, de 14 de agosto de 2018.",
        "Altera a Lei nº 13.709, de 14 de agosto de 2018.\n\n**Art. 1º** Esta Lei altera a Lei nº 13.709/2018.\n"),
    "federal/leis-ordinarias/1950/lei-50-1950-01-01.md": norm(
        "Lei nº 50 de 01/01/1950", "50", "1950-01-01", "Norma federal homônima.", "**Art. 1º** Texto.\n"),
    "estaduais/SP/leis-ordinarias/2019/lei-50-2019-01-01.md": norm(
        "Lei nº 50, de 01/01/2019", "50", "2019-01-01", "Norma estadual citada.", "**Art. 1º** Texto.\n", "SP"),
    "estaduais/SP/leis-ordinarias/2020/lei-100-2020-02-01.md": norm(
        "Lei nº 100, de 01/02/2020", "100", "2020-02-01", "Norma estadual que cita.",
        "**Art. 1º** Aplica-se a Lei nº 50 e a Lei Federal nº 13.709/2018.\n\n"
        "**Art. 2º** Revoga-se a Lei Federal nº 50, de 1º de janeiro de 1950.\n", "SP"),
    "estaduais/SP/leis-ordinarias/_fonte/ignorada.md": "não é norma",
}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("acervo")
    source = root / "leis"
    for relative, text in FILES.items():
        file = source / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    build(source, root / "leis.duckdb", workers=1, log=lambda _: None)
    item = Corpus(root / "leis.duckdb", source)
    yield item
    item.close()


@pytest.fixture
def client(tmp_path, corpus):
    with TestClient(create_app(create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}"), corpus)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        yield test


def test_header_and_citations_are_parsed():
    meta, body = parse(FILES["federal/leis-ordinarias/2018/lei-13709-2018-08-14.md"])
    row = describe("federal/leis-ordinarias/2018/lei-13709-2018-08-14.md", meta, body)
    assert row["id"] == LGPD and row["kind"] == "lei" and row["num"] == 13709 and row["juris"] == "BR"
    found = {(c[0], c[2], c[3], c[4]): c[5] for c in citations(body)}
    assert found[("lei", 13853, 2019, "amended_by")] == "Art. 55-A"
    assert ("cf", 0, None, "cites") in found


def test_build_resolves_edges_by_jurisdiction(corpus):
    stats = corpus.stats()
    assert stats["norms"] == 6 and stats["available"]
    edges, totals = corpus.neighbors([SP_CITING], limit=10)
    pairs = {(e["source"], e["target"], e["type"]) for e in edges}
    assert (SP_CITING, SP_CITED, "NORM_CITES_NORM") in pairs
    assert (SP_CITING, LGPD, "NORM_CITES_NORM") in pairs
    assert (SP_CITING, FEDERAL_50, "NORM_REVOKES_NORM") in pairs
    assert totals[SP_CITING] == 3
    edges, _ = corpus.neighbors([LGPD], limit=10)
    pairs = {(e["source"], e["target"], e["type"]): e for e in edges}
    assert pairs[(AMENDING, LGPD, "NORM_AMENDS_NORM")]["document"] in (AMENDING, LGPD)
    assert (LGPD, "lex:constituicao", "NORM_CITES_NORM") in pairs


def test_search_and_limits(corpus):
    assert corpus.search("13.709")[0]["id"] == LGPD
    assert corpus.search("proteção de dados")[0]["id"] == LGPD
    edges, totals = corpus.neighbors([LGPD], limit=1)
    assert len(edges) == 1 and totals[LGPD] > 1


def test_graph_api_expands_corpus_from_demo(client):
    local = client.get("/api/graph?root=LGPD&depth=1").json()
    assert any(e["type"] == "NORM_FULL_TEXT" and e["target"] == LGPD for e in local["edges"])
    route = client.get(f"/api/graph?root={MAIN}&depth=3&target={AMENDING}").json()
    assert route["paths"][AMENDING]
    limited = client.get(f"/api/graph?root={LGPD}&depth=1&limit=1").json()
    assert limited["limits"][LGPD]["total"] > 1
    found = client.get("/api/graph/search", params={"q": "LGPD"}).json()
    assert {n["id"] for n in found} >= {"LGPD", LGPD}
    doc = client.get(f"/api/documents/{LGPD}").json()
    assert doc["sections"]["Art. 55-A"].startswith("**Art. 55-A**")
    assert any(e["type"] == "DOCUMENT_CITES_NORM" for e in doc["relationships"])
    assert client.get(f"/api/graph/entities/{SP_CITED}").json()["label"].endswith("· SP")


def test_upload_links_cited_norms(client):
    result = client.post("/api/documents/upload",
                         files={"file": ("parecer.md", "## Base legal\nAplica-se a Lei 13.709/2018.", "text/markdown")})
    doc = result.json()
    links = client.get(f"/api/graph?root={doc['id']}&depth=1").json()["edges"]
    assert any(e["type"] == "DOCUMENT_CITES_NORM" and e["target"] == LGPD for e in links)


def test_demo_runs_without_corpus(tmp_path):
    app = create_app(create_engine(f"sqlite:///{tmp_path / 'x.sqlite'}"), Corpus(tmp_path / "missing.duckdb"))
    with TestClient(app) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        assert test.get("/api/corpus").json() == {"available": False}
        assert test.get("/api/corpus/search?q=lei").status_code == 503
        assert test.get(f"/api/documents/{LGPD}").status_code == 404
        assert test.get(f"/api/graph?root={LGPD}").json()["nodes"] == []
