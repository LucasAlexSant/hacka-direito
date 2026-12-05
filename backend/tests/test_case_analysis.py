"""Análise sobre todas as peças (fase 3): busca por seção, análises com NeuraLake simulado, escopo, chat e acervo de
citações. O pipeline real de síntese roda; só o provedor externo é simulado."""
import json
import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, generation, llm, main
from backend.app import processes as cases
from backend.app.corpus import Corpus
from backend.app.corpus_build import build
from backend.app.generation import context_payload
from backend.app.main import create_app
from backend.app.store import ROOT, Store
from backend.tests.test_arguments import REPLY_TEXT, build_case
from backend.tests.test_processes import FILES

FIXTURES = ROOT / "data/fixtures"


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("acervo-analise")
    for relative, text in FILES.items():
        file = root / "leis" / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    build(root / "leis", root / "leis.duckdb", workers=1, log=lambda _: None)
    item = Corpus(root / "leis.duckdb", root / "leis")
    yield item
    item.close()


@pytest.fixture
def client(tmp_path, corpus, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    engine = create_engine(f"sqlite:///{tmp_path / 'analise.sqlite'}")
    with TestClient(create_app(engine, corpus)) as test:
        test.headers.update(token("mariana"))
        test.engine = engine
        yield test


def token(actor):
    return {"Authorization": "Bearer " + auth.issue(actor)}


def sample(client):
    """Sala de demonstração completa (inicial, contestação, réplica, decisão), com o cliente no Polo ativo."""
    room = client.post("/api/processes/sample?completo=true").json()
    return room["id"], {d["piece"]: d["id"] for d in room["case_documents"]}


def upload(client, name, fixture, pid=None):
    url = "/api/processes" if pid is None else f"/api/processes/{pid}/documents"
    response = client.post(url, files={"file": (name, (FIXTURES / fixture).read_bytes(), "text/markdown")})
    assert response.status_code == 200, response.text
    return response.json()


def neuralake(monkeypatch, text=None):
    """Simula o provedor NeuraLake: responde `text`, ou cita a primeira peça enviada. Devolve os envios recebidos."""
    sent = []

    def post(url, **kwargs):
        sent.append(kwargs["json"])
        cited = re.search(r"DOC-PROC-[0-9a-f]+", str(kwargs["json"])).group(0)
        body = text or f"Resposta com base na peça [{cited}]."
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "model": "neuralake-teste", "choices": [{"message": {"content": body}}]})

    monkeypatch.setattr(llm.httpx, "post", post)
    return sent


def spy(monkeypatch):
    """Registra cada síntese (tarefa, fontes e opções); o pipeline real de síntese continua valendo."""
    calls, real = [], generation.synthesize

    def record(task, date, documents, **options):
        calls.append({"task": task, "documents": documents, **options})
        return real(task, date, documents, **options)

    monkeypatch.setattr(main, "synthesize", record)
    return calls


def finished(client, job):
    """Espera a tarefa terminar e devolve a tarefa final."""
    for _ in range(400):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "em andamento":
            return job
        time.sleep(0.02)
    raise AssertionError(job)


def test_busca_por_secao_traz_trecho_da_peca_certa(client):
    pid, docs = sample(client)
    with client.engine.begin() as conn:
        s = Store(conn)
        record = s.get("processes", pid)
        sections = {piece: s.get("documents", doc)["sections"] for piece, doc in docs.items()}
        juros = {d["id"]: d["content"] for d in cases.room_sources(s, record, "juros", list(docs.values()))}
        multa = {d["id"]: d["content"] for d in cases.room_sources(s, record, "multa excessiva", list(docs.values()))}
    juros_contestacao = next(name for name in sections["contestação"] if "JUROS" in name.upper())
    assert f"### {juros_contestacao}\n" in juros[docs["contestação"]]
    multa_titles = {piece: [name for name in sections[piece] if "MULTA" in name.upper()]
                    for piece in ("petição inicial", "réplica")}
    assert any(f"### {name}\n" in multa.get(docs[piece], "") for piece, names in multa_titles.items() for name in names)
    assert f"### {juros_contestacao}" not in multa.get(docs["contestação"], "")


def test_context_payload_respeita_limit():
    docs = [{"id": "DOC-PROC-aaaaaaaaaa", "title": "t", "status": "s", "content": "x" * 5000, "limit": 1200},
            {"id": "DOC-PROC-bbbbbbbbbb", "title": "t", "status": "s", "content": "y" * 5000, "limit": 5000},
            {"id": "DOC-PROC-cccccccccc", "title": "t", "status": "s", "content": "z" * 5000}]
    sources = context_payload("pergunta", "2026-12-04", docs, chars=2800)["sources"]
    assert len(sources["DOC-PROC-aaaaaaaaaa"]["text"]) == 1200
    assert len(sources["DOC-PROC-bbbbbbbbbb"]["text"]) == 5000
    assert len(sources["DOC-PROC-cccccccccc"]["text"]) == 2800


def test_analise_cita_peca_e_secao_e_valida_citacoes(client, monkeypatch):
    pid, docs = sample(client)
    contestacao = docs["contestação"]
    neuralake(monkeypatch, f"Os juros de mora são controvertidos [{contestacao} II.1].")
    calls = spy(monkeypatch)
    job = finished(client, client.post(f"/api/processes/{pid}/analyses", json={"mode": "criticos"}).json())
    assert job["status"] == "concluída", job
    result = job["result"]["result"]
    assert result["status"] == "generated" and result["sources"] == [contestacao]
    assert [d["id"] for d in result["documents"]] == [contestacao]
    assert any(d["id"] == contestacao and "### " in d["content"] for d in calls[-1]["documents"])

    # Citação de peça fora das fontes não passa: a análise falha em vez de ser gravada.
    neuralake(monkeypatch, "Conclusão sem fonte [DOC-PROC-0000000000].")
    failed = finished(client, client.post(f"/api/processes/{pid}/analyses", json={"mode": "resumo"}).json())
    assert failed["status"] == "erro" and "fontes verificáveis" in failed["error"]


def test_analise_fica_desatualizada_com_peca_nova(client, monkeypatch):
    neuralake(monkeypatch)
    pid = upload(client, "inicial.md", "processo-exemplo-inicial.md")["id"]
    first_doc = client.get(f"/api/processes/{pid}").json()["documents"][0]
    scoped = finished(client, client.post(f"/api/processes/{pid}/analyses",
                                          json={"mode": "resumo", "scope": "selecao", "documents": [first_doc]}).json())
    everything = finished(client, client.post(f"/api/processes/{pid}/analyses", json={"mode": "resumo"}).json())
    assert scoped["status"] == "concluída" and everything["status"] == "concluída"

    upload(client, "contestacao.md", "processo-exemplo.md", pid)
    new_doc = next(d for d in client.get(f"/api/processes/{pid}").json()["documents"] if d != first_doc)
    analyses = {a["scope"]: a for a in client.get(f"/api/processes/{pid}/analyses").json()}
    assert analyses["todas"]["outdated"] is True and analyses["todas"]["new_documents"] == [new_doc]
    assert analyses["selecao"]["outdated"] is False and analyses["selecao"]["new_documents"] == []


def test_modo_responder_envia_so_teses_sem_resposta_marcadas(client, monkeypatch):
    # Cliente no Polo passivo: a réplica do Polo ativo é a única tese adversária que o cliente não rebateu depois.
    pid, _ = build_case(client, monkeypatch)
    move_client(client, pid, "Polo passivo")
    neuralake(monkeypatch)
    calls = spy(monkeypatch)
    answered = client.post(f"/api/processes/{pid}/analyze", json={"mode": "responder"})
    assert answered.status_code == 200, answered.text
    call = calls[-1]
    assert call["words"] == 600 and "[COMPLETAR]" in call["task"]
    quadro = call["facts"]["quadro_de_argumentos"]
    assert [(item["lado"], item["texto"], item["status"]) for item in quadro] == [
        ("Polo ativo", REPLY_TEXT, "alegada")]

    client.post(f"/api/processes/{pid}/analyze", json={"mode": "resumo"})
    assert len(calls[-1]["facts"]["quadro_de_argumentos"]) == 4


def test_favor_cliente_exige_lado_do_cliente(client, monkeypatch):
    neuralake(monkeypatch)
    pid = client.post("/api/processes/rooms", json={"title": "Sem lado definido"}).json()["id"]
    upload(client, "inicial.md", "processo-exemplo-inicial.md", pid)
    for mode in ("favor_cliente", "favor_adversario"):
        refused = client.post(f"/api/processes/{pid}/analyses", json={"mode": mode})
        assert refused.status_code == 409
        assert refused.json() == {"detail": "Defina o lado do cliente para esta análise."}
        assert client.post(f"/api/processes/{pid}/analyze", json={"mode": mode}).status_code == 409

    move_client(client, pid, "Polo passivo")
    defended = client.post(f"/api/processes/{pid}/analyze", json={"mode": "defesa"})
    assert defended.status_code == 200 and defended.json()["mode"] == "favor_cliente"
    accepted = finished(client, client.post(f"/api/processes/{pid}/analyses", json={"mode": "acusacao"}).json())
    assert accepted["status"] == "concluída" and accepted["result"]["mode"] == "acusacao"


def test_chat_da_sala_grava_historico_e_respeita_equipe(client, monkeypatch):
    neuralake(monkeypatch)
    pid, _ = sample(client)
    asked = client.post(f"/api/processes/{pid}/ask", json={"question": "Quais juros são pedidos?"})
    assert asked.status_code == 200, asked.text
    lines = [json.loads(line) for line in asked.text.splitlines()]
    assert [line["type"] for line in lines] == ["context", "answer"]
    answer = lines[1]["answer"]
    assert answer["id"].startswith("CHT-") and answer["documents"]

    history = client.get(f"/api/processes/{pid}/chats").json()
    assert [c["question"] for c in history] == ["Quais juros são pedidos?"]
    assert history[0]["actor"] == "mariana" and history[0]["sources"]
    assert client.post(f"/api/processes/{pid}/ask", json={"question": "x" * 1501}).status_code == 422

    client.headers.update(token("felipe"))
    assert client.post(f"/api/processes/{pid}/ask", json={"question": "juros"}).status_code == 404
    assert client.get(f"/api/processes/{pid}/chats").status_code == 404


def test_unverified_considera_todas_as_pecas(client, corpus):
    pid, _ = sample(client)
    with client.engine.begin() as conn:
        s = Store(conn, corpus)
        record = s.get("processes", pid)
        # Súmula 43 só aparece na contestação, que não é a primeira peça da sala: não é citação sem fonte.
        outside = cases.unverified(s, record, "A tese apoia-se na Súmula 43 do STJ e na Súmula 7 do STJ.", [])
    assert outside == ["Súmula 7 do STJ"]


def test_resumo_da_peca_aparece_na_sala_e_nas_analises(client, monkeypatch):
    pid, docs = sample(client)
    inicial = docs["petição inicial"]
    neuralake(monkeypatch, f"A petição pede juros de mora [{inicial}].")
    job = finished(client, client.post(f"/api/processes/{pid}/documents/{inicial}/digest").json())
    assert job["status"] == "concluída", job
    summary = {d["id"]: d["summary"] for d in client.get(f"/api/processes/{pid}").json()["case_documents"]}
    assert summary[inicial]["answer"].startswith("A petição pede juros de mora")
    assert summary[docs["contestação"]] is None

    calls = spy(monkeypatch)
    client.post(f"/api/processes/{pid}/analyze", json={"mode": "resumo"})
    entries = calls[-1]["facts"]["resumos_das_pecas"]
    assert [e["documento"] for e in entries] == [inicial]
    assert "cite a peça, não o resumo" in entries[0]["observacao"]


def move_client(client, pid, side):
    """Troca o polo do cliente. A amostra declara a Nexora como cliente no Polo ativo, e a sala não troca o polo com
    parte cliente no polo antigo: a marca sai antes, pela ficha de partes."""
    parties = client.get(f"/api/processes/{pid}").json()["declared_parties"]
    for party in parties:
        party["client"] = False
    assert client.put(f"/api/processes/{pid}/parties", json={"parties": parties}).status_code == 200
    assert client.patch(f"/api/processes/{pid}", json={"client_side": side}).status_code == 200
