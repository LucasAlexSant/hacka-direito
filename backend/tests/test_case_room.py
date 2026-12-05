"""Sala do processo (fase 1): várias peças, agregados, arestas, migração, acesso por equipe e segredo de justiça."""
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, llm
from backend.app.corpus import Corpus
from backend.app.corpus_build import build
from backend.app.main import create_app
from backend.app.store import ROOT, Store, metadata, today
from backend.tests.test_processes import FILES

CC = "lex:federal:leis-ordinarias:2002:lei-10406-2002-01-10"
LGPD = "lex:federal:leis-ordinarias:2018:lei-13709-2018-08-14"
SUMULA_54 = "lex:jurisprudencia:stj:sumulas:sumula-54"
NUMBER = "1023456-79.2025.8.26.0100"
FIXTURES = ROOT / "data/fixtures"


def token(actor):
    return {"Authorization": "Bearer " + auth.issue(actor)}


def fixture_bytes(name):
    return (FIXTURES / name).read_bytes()


def cnj_with_check(seq, year, segment, tr, origin):
    """Número CNJ com dígito verificador válido (módulo 97, Resolução CNJ 65/2008)."""
    check = 98 - int(f"{seq}{year}{segment}{tr}{origin}00") % 97
    return f"{seq}-{check:02d}.{year}.{segment}.{tr}.{origin}"


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("acervo-salas")
    for relative, text in FILES.items():
        file = root / "leis" / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    build(root / "leis", root / "leis.duckdb", workers=1, log=lambda _: None)
    item = Corpus(root / "leis.duckdb", root / "leis")
    yield item
    item.close()


@pytest.fixture
def app_client(tmp_path):
    """Cliente sem acervo, autenticado como Mariana (criadora das salas)."""
    with TestClient(create_app(create_engine(f"sqlite:///{tmp_path / 'salas.sqlite'}"))) as test:
        test.headers.update(token("mariana"))
        yield test


@pytest.fixture
def corpus_client(tmp_path, corpus):
    """Cliente com acervo sintético, para citações de normas e precedentes."""
    with TestClient(create_app(create_engine(f"sqlite:///{tmp_path / 'salas-acervo.sqlite'}"), corpus)) as test:
        test.headers.update(token("mariana"))
        yield test


def upload(client, name, payload, path=None):
    url = "/api/processes" if path is None else f"/api/processes/{path}/documents"
    return client.post(url, files={"file": (name, payload, "text/markdown")})


def test_cria_sala_vazia_e_rejeita_numero_invalido_ou_duplicado(app_client):
    empty = app_client.post("/api/processes/rooms", json={"title": "Sala sem número"})
    assert empty.status_code == 201
    assert empty.json()["id"].startswith("PROC-") and empty.json()["documents"] == []
    created = app_client.post("/api/processes/rooms", json={"number": NUMBER})
    assert created.status_code == 201 and created.json()["id"] == "PROC-10234567920258260100"
    duplicate = app_client.post("/api/processes/rooms", json={"number": "10234567920258260100"})
    assert duplicate.status_code == 409 and "PROC-10234567920258260100" in duplicate.json()["detail"]
    invalid = app_client.post("/api/processes/rooms", json={"number": "1023456-11.2025.8.26.0100"})
    assert invalid.status_code == 422 and "dígito verificador esperado 79" in invalid.json()["detail"]


def test_duas_pecas_somam_partes_normas_alertas_e_cronologia(corpus_client):
    room = corpus_client.post("/api/processes/sample?completo=true").json()
    names = [p["name"] for p in room["parties"]]
    assert len(names) == len(set(names))
    assert {"Nexora Serviços Financeiros S.A.", "DataCloud Tecnologia Ltda."} <= set(names)
    assert {CC, LGPD} <= {n["id"] for n in room["norms"]}
    assert SUMULA_54 in {p["id"] for p in room["precedents"]}
    protocols = [e for e in room["timeline"] if e["source"] == "protocolo"]
    assert len(protocols) == 4
    dates = [e["date"] for e in room["timeline"]]
    assert dates == sorted(dates)
    assert all(alert["documents"] for alert in room["alerts"] if alert["kind"] != "movimentação_nova")
    assert [d["piece"] for d in room["case_documents"]] == [
        "petição inicial", "contestação", "réplica", "decisão interlocutória"]


def test_upload_com_cnj_existente_entra_na_mesma_sala(app_client):
    first = upload(app_client, "inicial.md", fixture_bytes("processo-exemplo-inicial.md")).json()
    assert first["matched"] is False
    second = upload(app_client, "contestacao.md", fixture_bytes("processo-exemplo.md")).json()
    assert second["matched"] is True and second["id"] == first["id"]
    assert len(second["documents"]) == 2


def test_mesma_peca_duas_vezes_da_409(app_client):
    room = upload(app_client, "inicial.md", fixture_bytes("processo-exemplo-inicial.md")).json()
    again = upload(app_client, "inicial.md", fixture_bytes("processo-exemplo-inicial.md"))
    assert again.status_code == 409 and again.json()["detail"] == "Esta peça já está nos autos."
    assert len(app_client.get(f"/api/processes/{room['id']}").json()["documents"]) == 1


def test_remover_peca_recalcula_agregados_e_arestas(corpus_client):
    pid = corpus_client.post("/api/processes/rooms", json={"number": NUMBER}).json()["id"]
    first = f"Processo nº {NUMBER}. Aplica-se o art. 413 do Código Civil.\n".encode()
    second = f"Processo nº {NUMBER}. Aplica-se o art. 39 da Lei nº 13.709/2018 (LGPD).\n".encode()
    upload(corpus_client, "civil.md", first, path=pid)
    kept = upload(corpus_client, "lgpd.md", second, path=pid).json()
    assert {LGPD, CC} <= {n["id"] for n in kept["norms"]}
    lgpd_piece = kept["added"]
    assert corpus_client.delete(f"/api/processes/{pid}/documents/{lgpd_piece}").status_code == 200
    room = corpus_client.get(f"/api/processes/{pid}").json()
    assert LGPD not in {n["id"] for n in room["norms"]} and CC in {n["id"] for n in room["norms"]}
    edges = corpus_client.get(f"/api/graph?root={pid}&depth=1").json()["edges"]
    cited = {e["target"] for e in edges if e["type"] == "CASE_CITES_NORM"}
    assert LGPD not in cited and CC in cited


def test_migracao_de_registro_antigo_e_idempotente(tmp_path):
    url = f"sqlite:///{tmp_path / 'antigo.sqlite'}"
    engine = create_engine(url)
    metadata.create_all(engine)
    pid, doc = "PROC-antigo", "DOC-PROC-antigo"
    text = f"Processo nº {NUMBER}. Contestação da ré.\n"
    with engine.begin() as conn:
        s = Store(conn)
        s.ingest(doc, {"Texto": text}, content=text, method="extração", title="Contestação · antigo", source="upload",
                 type="Processo judicial", author="Não identificado", date=today(), start=None, end=None,
                 status="anexado", version=1, authority=1,
                 metadata={"format": ".md", "bytes": len(text), "process": pid, "classification": "processo",
                           "file": "antigo.md"})
        s.node(pid, "LegalCase", "Processo antigo", document=doc, number=NUMBER)
        s.edge(doc, pid, "DOCUMENT_SUPPORTS", doc, "Texto", method="extração")
        s.put("processes", pid, document=doc, title="Processo antigo", file="antigo.md", format=".md", bytes=len(text),
              pages=None, chars=len(text), sections=["Texto"], date=today(), actor="mariana", synthetic=False,
              corpus=False, number=NUMBER, cnj=None, numbers=[], court=None, classe=None, piece="contestação",
              parties=[], value=None, timeline=[], deadlines=[], requests=[], norms=[], precedents=[],
              unresolved=[], alerts=[], suppliers=[], contracts=[], contract_links=[], movements=[])
    for _ in range(2):
        with TestClient(create_app(engine)) as client:
            client.headers.update(token("mariana"))
            assert client.get(f"/api/processes/{pid}").json()["documents"] == [doc]
    with engine.begin() as conn:
        s = Store(conn)
        edges = s.all("relationships")
        assert [e["target"] for e in edges if e["source"] == pid and e["type"] == "CASE_HAS_DOCUMENT"] == [doc]
        assert not [e for e in edges if e["type"] == "DOCUMENT_SUPPORTS" and e["target"] == pid]
        assert s.get("processes", pid)["members"] == ["mariana", "ricardo"]


def test_quem_nao_e_da_equipe_recebe_404(app_client):
    room = app_client.post("/api/processes/sample?completo=true").json()
    pid, doc = room["id"], room["documents"][0]
    app_client.headers.update(token("felipe"))
    assert pid not in [p["id"] for p in app_client.get("/api/processes").json()]
    assert app_client.get(f"/api/processes/{pid}").status_code == 404
    assert app_client.get(f"/api/documents/{doc}").status_code == 404
    assert doc not in [d["id"] for d in app_client.get("/api/documents").json()]
    app_client.headers.update(token("ricardo"))
    assert pid in [p["id"] for p in app_client.get("/api/processes").json()]
    assert app_client.get(f"/api/processes/{pid}").status_code == 200


def test_segredo_de_justica_bloqueia_provedor_externo(app_client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_LOCAL_LLM_URL", "http://127.0.0.1:9/v1/chat/completions")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    room = app_client.post("/api/processes/rooms", json={"title": "Sigiloso", "secret": True}).json()
    upload(app_client, "inicial.md", fixture_bytes("processo-exemplo-inicial.md"), path=room["id"])
    refused = app_client.post(f"/api/processes/{room['id']}/analyze", json={"mode": "resumo"})
    assert refused.status_code == 503 and "modelo local" in refused.json()["detail"]

    calls = []

    def answer(url, **kwargs):
        calls.append(url)
        cited = llm_piece_id(kwargs["json"])
        return httpx_response(url, f"Resumo da peça [{cited}].")

    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "local")
    monkeypatch.setattr(llm.httpx, "post", answer)
    answered = app_client.post(f"/api/processes/{room['id']}/analyze", json={"mode": "resumo"})
    assert answered.status_code == 200, answered.text
    assert calls and all(url == "http://127.0.0.1:9/v1/chat/completions" for url in calls)


def llm_piece_id(payload):
    return re.search(r"DOC-PROC-[0-9a-f]{10}", str(payload)).group(0)


def httpx_response(url, text):
    return httpx.Response(200, request=httpx.Request("POST", url), json={
        "model": "local", "choices": [{"message": {"content": text}}]})


def test_sala_sem_peca_nao_analisa(app_client):
    room = app_client.post("/api/processes/rooms", json={"title": "Vazia"}).json()
    assert app_client.post(f"/api/processes/{room['id']}/analyze", json={"mode": "resumo"}).status_code == 409
    assert app_client.post(f"/api/processes/{room['id']}/consistency").status_code == 409


def test_peca_com_cnj_divergente_gera_alerta(app_client):
    room = app_client.post("/api/processes/rooms", json={"number": NUMBER}).json()
    other = cnj_with_check("0000123", "2025", "8", "26", "0200")
    text = f"Processo nº {other}. Trata-se de outra ação.\n".encode()
    added = upload(app_client, "outro.md", text, path=room["id"]).json()
    kinds = {a["kind"] for a in added["alerts"]}
    assert "cnj_divergente" in kinds
    divergent = next(a for a in added["alerts"] if a["kind"] == "cnj_divergente")
    assert divergent["documents"] == [added["added"]]
