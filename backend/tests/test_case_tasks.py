"""Tarefas, prazos, notas e avisos da sala (fase 4): regra do CPC, propostas do DataJud e da decisão, notas fora da IA
e aviso de vencimento sem nome de parte."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, datajud, prazos
from backend.app.main import create_app
from backend.app.store import ROOT, Store
from backend.tests.test_case_analysis import neuralake, spy


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_CORPUS", "")
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake,webhook")
    engine = create_engine(f"sqlite:///{tmp_path / 'tarefas.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


@pytest.fixture
def tribunal_holidays(tmp_path, monkeypatch):
    """Feriado do TJSP em arquivo temporário; o cache de feriados é limpo antes e depois."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "feriados.json").write_text(json.dumps({"TJSP": ["2026-07-09"]}), encoding="utf-8")
    monkeypatch.setattr(prazos, "ROOT", tmp_path)
    prazos.local_holidays.cache_clear()
    yield
    prazos.local_holidays.cache_clear()


def sample(client):
    """Sala de demonstração completa (inicial, contestação, réplica, decisão), do TJSP."""
    room = client.post("/api/processes/sample?completo=true").json()
    return room["id"], {d["piece"]: d["id"] for d in room["case_documents"]}


def notifications(client):
    with client.engine.begin() as conn:
        return Store(conn).all("notifications")


def test_prazo_calculado_com_feriado_do_tribunal_e_recesso(client, tribunal_holidays):
    pid, _ = sample(client)
    # Segunda, 6/7/2026, mais 3 dias úteis: 7, 8 e (9 é feriado do TJSP) 10. Vencimento em 10/7/2026.
    task = client.post(f"/api/processes/{pid}/tasks", json={"title": "Réplica", "kind": "prazo", "start": "2026-07-06",
                                                           "amount": 3, "unit": "dias úteis"}).json()
    assert task["due"] == "2026-07-10" and task["computed"]["vencimento"] == "2026-07-10"
    assert task["computed"]["feriados_excluidos"] == ["2026-07-09"] and "art. 219" in task["computed"]["regra"]
    # Terça, 15/12/2026: 16, 17 e 18 contam; o recesso de 20/12 a 20/1 suspende o prazo até 29/1/2027.
    recess = client.post(f"/api/processes/{pid}/tasks", json={"title": "Quesitos", "kind": "prazo", "start": "2026-12-15",
                                                             "amount": 10, "unit": "dias úteis"}).json()
    assert recess["due"] == "2027-01-29" and recess["computed"]["dias_em_recesso"] > 0


def test_intimacao_do_datajud_vira_tarefa_proposta(client, monkeypatch):
    pid, _ = sample(client)
    body = {"hits": {"hits": [{"_source": {"movimentos": [
        {"dataHora": "2026-03-02T10:00:00", "nome": "Intimação eletrônica expedida"},
        {"dataHora": "2026-03-03T09:00:00", "nome": "Juntada de petição"}]}}]}}
    monkeypatch.setattr(datajud, "blocked", lambda: None)
    monkeypatch.setattr(datajud, "api_key", lambda: "chave-de-teste")
    monkeypatch.setattr(datajud, "fetch", lambda number, court, key: body)
    assert client.post(f"/api/processes/{pid}/datajud").status_code == 200

    moves = [t for t in client.get(f"/api/processes/{pid}/tasks").json() if t["origin"]["type"] == "movimento"]
    assert len(moves) == 1
    task = moves[0]
    assert task["status"] == "proposta" and task["kind"] == "prazo"
    assert task["start"] == "2026-03-02" and task["amount"] is None and task["due"] is None
    # A pessoa informa o prazo e confirma: a proposta vira aberta e recebe o vencimento.
    confirmed = client.patch(f"/api/tasks/{task['id']}", json={"status": "aberta", "amount": 15, "unit": "dias úteis"}).json()
    assert confirmed["status"] == "aberta" and confirmed["due"] and confirmed["computed"]["prazo"] == 15


def test_prazo_da_decisao_vira_tarefa_com_inicio_no_protocolo(client):
    pid, docs = sample(client)
    tasks = [t for t in client.get(f"/api/processes/{pid}/tasks").json() if t["origin"]["type"] == "decisão"]
    assert len(tasks) == 1
    task = tasks[0]
    assert task["status"] == "proposta" and task["kind"] == "prazo"
    assert task["origin"]["ref"].startswith(docs["decisão interlocutória"] + ":")
    # "prazo de 15 (quinze) dias úteis" da decisão, contado do protocolo da peça (15/5/2025).
    assert task["start"] == "2025-05-15" and task["amount"] == 15 and task["unit"] == "dias úteis"
    assert task["due"] == "2025-06-05"


def test_nota_sem_ai_nao_vai_para_a_ia(client, monkeypatch):
    pid, docs = sample(client)
    client.post(f"/api/processes/{pid}/notes", json={"text": "Rascunho interno NOTA-INTERNA-7", "document": docs["contestação"]})
    client.post(f"/api/processes/{pid}/notes", json={"text": "Pode usar: NOTA-LIBERADA-9", "ai": True})
    sent = neuralake(monkeypatch)
    calls = spy(monkeypatch)
    assert client.post(f"/api/processes/{pid}/analyze", json={"mode": "resumo"}).status_code == 200
    payload = str(sent) + str(calls[-1]["facts"])
    assert "NOTA-LIBERADA-9" in payload
    assert "NOTA-INTERNA-7" not in payload


def test_aviso_de_vencimento_sem_nome_de_parte(client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_DATE", "2026-07-06")
    monkeypatch.setenv("LEXGRAPH_WEBHOOK_URL", "http://127.0.0.1:9/hook")
    pid, _ = sample(client)
    client.post(f"/api/processes/{pid}/tasks", json={"title": "Réplica à contestação", "kind": "prazo",
                                                    "start": "2026-07-06", "amount": 3, "unit": "dias úteis"})
    client.post(f"/api/processes/{pid}/tasks", json={"title": "Perícia", "kind": "prazo", "start": "2026-07-06",
                                                    "amount": 30, "unit": "dias corridos"})
    texts = [n["text"] for n in notifications(client)]
    # Até cinco dias úteis a partir de 6/7/2026 (13/7): a réplica (3 dias úteis, vence em 9/7) avisa; a perícia, não.
    assert any("Réplica à contestação" in text and "2026-07-09" in text for text in texts)
    assert not any("Perícia" in text for text in texts)
    assert texts and all("Nexora" not in text and "DataCloud" not in text for text in texts)


def test_mudar_quantidade_recalcula_vencimento_e_lista_por_data(client):
    pid, _ = sample(client)
    first = client.post(f"/api/processes/{pid}/tasks", json={"title": "Prova", "kind": "prazo", "start": "2026-03-02",
                                                            "amount": 5, "unit": "dias corridos"}).json()
    # 2/3 + 5 dias corridos = 7/3 (sábado), prorrogado para segunda, 9/3.
    assert first["due"] == "2026-03-09"
    moved = client.patch(f"/api/tasks/{first['id']}", json={"amount": 10}).json()
    assert moved["due"] == "2026-03-12" and moved["computed"]["prazo"] == 10
    undated = client.post(f"/api/processes/{pid}/tasks", json={"title": "Sem data"}).json()
    ordered = [t["id"] for t in client.get(f"/api/processes/{pid}/tasks").json()]
    assert ordered.index(first["id"]) < ordered.index(undated["id"])


def test_listagem_da_sala_traz_proximo_vencimento_e_vencidas(client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_DATE", "2026-07-06")
    pid, _ = sample(client)
    client.post(f"/api/processes/{pid}/tasks", json={"title": "Antiga", "kind": "prazo", "start": "2026-06-01",
                                                    "amount": 5, "unit": "dias corridos"})
    client.post(f"/api/processes/{pid}/tasks", json={"title": "Futura", "kind": "prazo", "start": "2026-07-06",
                                                    "amount": 9, "unit": "dias corridos"})
    room = next(r for r in client.get("/api/processes").json() if r["id"] == pid)
    # 1/6 + 5 dias corridos = 6/6 (sábado), prorrogado para 8/6: a tarefa antiga está vencida.
    assert room["overdue"] == 1 and room["next_due"] == "2026-06-08"
    # A listagem marca vencida (overdue) e, como a vencida também está no horizonte, soon; a futura não tem marca.
    flags = {t["title"]: (t["overdue"], t["soon"]) for t in client.get(f"/api/processes/{pid}/tasks").json()}
    assert flags["Antiga"] == (True, True) and flags["Futura"] == (False, False)


def test_nota_so_o_autor_edita(client):
    pid, _ = sample(client)
    client.headers.update({"Authorization": "Bearer " + auth.issue("ricardo")})
    by_ricardo = client.post(f"/api/processes/{pid}/notes", json={"text": "Confirmar com a cliente."}).json()
    client.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
    # Mariana não tem process:all: não altera nem apaga a nota de Ricardo.
    assert client.patch(f"/api/notes/{by_ricardo['id']}", json={"ai": True}).status_code == 403
    assert client.delete(f"/api/notes/{by_ricardo['id']}").status_code == 403
    own = client.post(f"/api/processes/{pid}/notes", json={"text": "Minha nota."}).json()
    assert client.patch(f"/api/notes/{own['id']}", json={"ai": True}).json()["ai"] is True
    assert client.delete(f"/api/notes/{own['id']}").json() == {"id": own["id"], "removed": True}


def test_sugestao_de_decisao_nao_duplica_ao_reprocessar(client):
    pid, docs = sample(client)
    decision = docs["decisão interlocutória"]
    filed = next(d["filed"] for d in client.get(f"/api/processes/{pid}").json()["case_documents"] if d["id"] == decision)
    # Reeditar a peça de juízo refaz os agregados da sala; a proposta já existente não pode ser repetida.
    assert client.patch(f"/api/processes/{pid}/documents/{decision}", json={"filed": filed}).status_code == 200
    decisions = [t for t in client.get(f"/api/processes/{pid}/tasks").json() if t["origin"]["type"] == "decisão"]
    assert len(decisions) == 1


def upload(client, name, fixture, pid=None):
    url = "/api/processes" if pid is None else f"/api/processes/{pid}/documents"
    response = client.post(url, files={"file": (name, (ROOT / "data/fixtures" / fixture).read_bytes(), "text/markdown")})
    assert response.status_code == 200, response.text
    return response.json()


def test_proposta_da_decisao_nao_muda_quando_entra_peca_com_prazo(client):
    # A contestação traz outro prazo e, pela ordem do processo, passaria antes da decisão. A proposta não pode mudar.
    pid = upload(client, "decisao.md", "processo-exemplo-decisao.md")["id"]
    before = [t for t in client.get(f"/api/processes/{pid}/tasks").json() if t["origin"]["type"] == "decisão"]
    assert len(before) == 1
    upload(client, "contestacao.md", "processo-exemplo.md", pid)
    after = [t for t in client.get(f"/api/processes/{pid}/tasks").json() if t["origin"]["type"] == "decisão"]
    assert len(after) == 1 and after[0]["origin"]["ref"] == before[0]["origin"]["ref"]
