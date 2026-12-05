"""Mapa de argumentos (fase 2): extração com IA simulada, status, quadro, grafo e chave de tarefa."""
import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, generation
from backend.app.arguments import NOTICE
from backend.app.main import create_app
from backend.app.store import ROOT, Store

CPC_341 = "Fato não impugnado na contestação: pode ser presumido verdadeiro (CPC, art. 341)."
FACT_UNPROVEN = "Tese de fato sem prova indicada (ônus da prova, CPC, art. 373)."
ACTIVE_CLIENT = "O cliente se manifestou depois sem rebater esta tese."
COUNTERPART_ANSWERED = "A parte contrária se manifestou depois sem rebater esta tese."
NO_ANSWER = "Sem resposta: nenhuma peça do cliente depois desta tese."
WAITING = "Aguarda resposta ou decisão."
DISPUTED = "Impugnada pelo cliente; aguarda decisão."
REJECTED = "Rejeitada pelo juízo."

FACT_TEXT = "A ré comunicou o incidente com atraso."
FINE_TEXT = "A multa excessiva não se justifica."
INTEREST_TEXT = "Os juros de mora não incidem desde o evento."
REPLY_TEXT = "A multa não é excessiva, pactuada entre empresas."


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    engine = create_engine(f"sqlite:///{tmp_path / 'args.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def fake_llm(monkeypatch, handler):
    """Substitui `generation.chat`. `handler(kind, payload)` devolve o objeto JSON da resposta; `kind` é
    'judge' (decisão) ou 'party' (peça de polo)."""
    def chat(messages, **kwargs):
        kind = "judge" if "lê uma decisão judicial" in messages[0]["content"] else "party"
        return json.dumps(handler(kind, json.loads(messages[1]["content"])), ensure_ascii=False)
    monkeypatch.setattr(generation, "chat", chat)


def wait_job(client, job):
    for _ in range(400):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "em andamento":
            break
        time.sleep(0.02)
    assert job["status"] == "concluída", job
    return job["result"]


def extract(client, pid, doc):
    response = client.post(f"/api/processes/{pid}/documents/{doc}/arguments/extract")
    assert response.status_code == 202, response.text
    return wait_job(client, response.json())


def confirm(client, pid, ids):
    response = client.post(f"/api/processes/{pid}/arguments/confirm", json={"ids": ids})
    assert response.status_code == 200, response.text


def theses(client, pid):
    return client.get(f"/api/processes/{pid}/arguments").json()


def find(items, fragment):
    return next(item for item in items if fragment in item["text"])


def columns(client, pid):
    """Quadro por coluna: {coluna: {texto da tese: motivos}}."""
    board = client.get(f"/api/processes/{pid}/board").json()
    return {name: {item["argument"]["text"]: item["reasons"] for item in items}
            for name, items in board["columns"].items()}


def first_title(client, doc_id):
    with client.engine.begin() as conn:
        return next(iter(Store(conn).get("documents", doc_id)["sections"]))


def sample_room(client):
    room = client.post("/api/processes/sample?completo=true").json()
    return room["id"], {d["piece"]: d["id"] for d in room["case_documents"]}


def move_client(client, pid, side):
    """Troca o polo do cliente. A amostra declara a Nexora como cliente no Polo ativo, e a sala não troca o polo com
    parte cliente no polo antigo: a marca sai antes, pela ficha de partes."""
    parties = client.get(f"/api/processes/{pid}").json()["declared_parties"]
    for party in parties:
        party["client"] = False
    assert client.put(f"/api/processes/{pid}/parties", json={"parties": parties}).status_code == 200
    assert client.patch(f"/api/processes/{pid}", json={"client_side": side}).status_code == 200


def first_section(payload):
    return payload["secoes"][0]["titulo"]


def first_words(payload, n=40):
    return payload["secoes"][0]["texto"][:n]


def scenario(kind, payload):
    """Roteiro da sala de demonstração: inicial (fato), contestação (multa excessiva e juros), réplica (rebate a
    multa) e decisão (rejeita a multa do polo passivo)."""
    if kind == "judge":
        decisions = [{"tese": t["id"], "resultado": "rejeitada", "secao": first_section(payload),
                      "trecho": first_words(payload)}
                     for t in payload["teses"] if t["lado"] == "Polo passivo" and "excessiva" in t["texto"]]
        return {"decisoes": decisions, "pontos_controvertidos": ["prazo de comunicação do incidente"]}
    piece = payload["tipo_da_peca"]
    if piece == "petição inicial":
        return {"teses": [{"texto": FACT_TEXT, "tipo": "fato", "secao": first_section(payload),
                           "premissas": ["Comunicação em 72 horas"],
                           "provas": [{"secao": first_section(payload), "trecho": first_words(payload)}],
                           "rebate": []}]}
    if piece == "contestação":
        return {"teses": [{"texto": FINE_TEXT, "tipo": "direito", "secao": first_section(payload),
                           "premissas": [], "provas": [], "rebate": []},
                          {"texto": INTEREST_TEXT, "tipo": "fato", "secao": first_section(payload),
                           "premissas": [], "provas": [], "rebate": []}]}
    if piece == "réplica":
        target = next(t["id"] for t in payload["teses_da_parte_contraria"] if "excessiva" in t["texto"])
        return {"teses": [{"texto": REPLY_TEXT, "tipo": "direito", "secao": first_section(payload),
                           "premissas": [], "provas": [], "rebate": [target]}]}
    return {"teses": []}


def build_case(client, monkeypatch):
    """Inicial, contestação e réplica confirmadas; a decisão fica como proposta de resultado."""
    fake_llm(monkeypatch, scenario)
    pid, docs = sample_room(client)
    confirm(client, pid, extract(client, pid, docs["petição inicial"])["ids"])
    confirm(client, pid, extract(client, pid, docs["contestação"])["ids"])
    confirm(client, pid, extract(client, pid, docs["réplica"])["ids"])
    proposal = extract(client, pid, docs["decisão interlocutória"])
    assert proposal["proposals"] == 1, proposal
    return pid, docs


def test_extracao_descarta_secao_inexistente_prova_sem_trecho_e_rebate_invalido(client, monkeypatch):
    def handler(kind, payload):
        title, text = first_section(payload), first_words(payload)
        return {"teses": [
            {"texto": "Multa de 20% devida pela comunicação tardia.", "tipo": "direito", "secao": title,
             "premissas": ["Comunicação após 72 horas"],
             "provas": [{"secao": title, "trecho": text}, {"secao": title, "trecho": "trecho que não existe"}],
             "rebate": ["ARG-inexistente"]},
            {"texto": "Tese com seção inventada.", "tipo": "fato", "secao": "SEÇÃO QUE NÃO EXISTE",
             "premissas": ["x"], "provas": [], "rebate": []}]}
    fake_llm(monkeypatch, handler)
    pid, docs = sample_room(client)
    result = extract(client, pid, docs["contestação"])
    assert result["proposals"] == 1
    arg = find(theses(client, pid), "Multa de 20%")
    assert len(arg["evidence"]) == 1 and arg["evidence"][0]["excerpt"]
    assert arg["rebuts"] == []
    assert arg["confirmed"] is False and arg["status"] == "proposta"


def test_status_impugnada_sem_impugnacao_e_acolhida(client, monkeypatch):
    pid, _ = build_case(client, monkeypatch)
    items = theses(client, pid)
    fine = find(items, FINE_TEXT)
    interest = find(items, "juros de mora")
    assert find(items, FACT_TEXT)["status"] == "sem impugnação"
    assert fine["status"] == "impugnada"
    assert interest["status"] == "sem impugnação"
    assert fine["ruling_proposal"]["result"] == "rejeitada" and fine["ruled"] is None
    accepted = client.patch(f"/api/arguments/{fine['id']}", json={"accept_ruling": True})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "rejeitada"
    assert accepted.json()["ruled"]["result"] == "rejeitada"
    assert accepted.json()["ruling_proposal"] is None


def test_quadro_com_cliente_polo_passivo_explica_cada_tese(client, monkeypatch):
    pid, _ = build_case(client, monkeypatch)
    move_client(client, pid, "Polo passivo")
    assert columns(client, pid) == {
        "favor": {},
        "contra": {FACT_TEXT: [CPC_341], INTEREST_TEXT: [FACT_UNPROVEN]},
        "sem_resposta": {REPLY_TEXT: [NO_ANSWER]},
        "em_disputa": {FINE_TEXT: [WAITING]},
    }
    # Decisão aceita: a tese do cliente que o juízo rejeitou passa para a coluna contra.
    client.patch(f"/api/arguments/{find(theses(client, pid), FINE_TEXT)['id']}", json={"accept_ruling": True})
    assert columns(client, pid)["contra"][FINE_TEXT] == [REJECTED]
    assert columns(client, pid)["em_disputa"] == {}


def test_quadro_com_cliente_polo_ativo_inverte_o_quadro(client, monkeypatch):
    pid, _ = build_case(client, monkeypatch)
    client.patch(f"/api/processes/{pid}", json={"client_side": "Polo ativo"})
    assert columns(client, pid) == {
        "favor": {FACT_TEXT: [COUNTERPART_ANSWERED]},
        "contra": {INTEREST_TEXT: [ACTIVE_CLIENT]},
        "sem_resposta": {},
        "em_disputa": {FINE_TEXT: [DISPUTED], REPLY_TEXT: [WAITING]},
    }


def test_quadro_sem_lado_do_cliente_devolve_aviso(client, monkeypatch):
    text = (ROOT / "data/fixtures/processo-exemplo-inicial.md").read_bytes()
    room = client.post("/api/processes/rooms", json={"title": "Sem lado"}).json()
    added = client.post(f"/api/processes/{room['id']}/documents",
                        files={"file": ("inicial.md", text, "text/markdown")},
                        data={"piece": "petição inicial", "side": "Polo ativo"}).json()
    created = client.post(f"/api/processes/{room['id']}/arguments",
                          json={"document": added["added"], "section": first_title(client, added["added"]),
                                "kind": "fato", "text": "Tese manual sem lado definido."})
    assert created.status_code == 201, created.text
    board = client.get(f"/api/processes/{room['id']}/board").json()
    assert board["columns"] is None and board["client"] is None
    assert board["notice"] == NOTICE


def test_proposta_nao_entra_no_grafo_e_confirmada_entra(client, monkeypatch):
    fake_llm(monkeypatch, scenario)
    pid, docs = sample_room(client)
    arg_id = extract(client, pid, docs["petição inicial"])["ids"][0]
    with client.engine.begin() as conn:
        assert Store(conn).get("entities", arg_id) is None
    confirm(client, pid, [arg_id])
    with client.engine.begin() as conn:
        node = Store(conn).get("entities", arg_id)
        assert node and node["type"] == "Argument"
        edges = [e["type"] for e in Store(conn).all("relationships") if arg_id in (e["source"], e["target"])]
        assert "CASE_HAS_ARGUMENT" in edges and "ARGUMENT_IN_DOCUMENT" in edges


def test_chave_do_job_muda_com_novas_teses_adversarias(client, monkeypatch):
    fake_llm(monkeypatch, scenario)
    pid, docs = sample_room(client)
    first = client.post(f"/api/processes/{pid}/documents/{docs['contestação']}/arguments/extract").json()
    wait_job(client, first)
    confirm(client, pid, extract(client, pid, docs["petição inicial"])["ids"])
    second = client.post(f"/api/processes/{pid}/documents/{docs['contestação']}/arguments/extract").json()
    assert second["id"] != first["id"]


def test_apagar_tese_remove_do_rebuts_das_outras(client):
    pid, docs = sample_room(client)
    autor = client.post(f"/api/processes/{pid}/arguments", json={
        "document": docs["petição inicial"], "section": first_title(client, docs["petição inicial"]),
        "side": "Polo ativo", "kind": "fato", "text": "Tese do autor para rebater."})
    assert autor.status_code == 201, autor.text
    autor = autor.json()
    defesa = client.post(f"/api/processes/{pid}/arguments", json={
        "document": docs["contestação"], "section": first_title(client, docs["contestação"]),
        "side": "Polo passivo", "kind": "direito", "text": "Tese da ré que rebate o autor.",
        "rebuts": [autor["id"]]})
    assert defesa.status_code == 201, defesa.text
    assert defesa.json()["rebuts"] == [autor["id"]]
    assert client.delete(f"/api/arguments/{autor['id']}").json() == {"id": autor["id"], "removed": True}
    assert find(theses(client, pid), "Tese da ré")["rebuts"] == []
