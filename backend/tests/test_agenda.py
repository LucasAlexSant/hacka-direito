"""Agenda do escritório (GET /api/agenda): tarefas abertas de todas as salas que o ator vê, com faixa e ordem por
vencimento. Dados sintéticos; a data de referência é 6/7/2026 (segunda), sem tribunal, então o horizonte é 13/7/2026."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth
from backend.app.main import create_app
from backend.app.store import Store

ZERO = {"vencidas": 0, "hoje": 0, "proximos": 0, "depois": 0, "sem_vencimento": 0}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_DATE", "2026-07-06")
    engine = create_engine(f"sqlite:///{tmp_path / 'agenda.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.engine = engine
        yield test


def token(actor):
    return {"Authorization": "Bearer " + auth.issue(actor)}


def room(client, title, actor="mariana", members=(), secret=False):
    response = client.post("/api/processes/rooms", headers=token(actor),
                           json={"title": title, "members": list(members), "secret": secret})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def put_task(client, pid, task_id, title, due, status="aberta", owner=None):
    """Grava tarefa direto no banco de teste, com vencimento explícito."""
    row = {"process": pid, "title": title, "kind": "prazo", "start": None, "amount": None, "unit": None, "due": due,
           "computed": None, "origin": {"type": "manual", "ref": None}, "owner": owner, "status": status,
           "created": "2026-07-06", "actor": "mariana"}
    with client.engine.begin() as conn:
        Store(conn).put("case_tasks", task_id, **row)


def agenda(client, actor="mariana", mine=False):
    response = client.get("/api/agenda", params={"mine": "true" if mine else "false"}, headers=token(actor))
    assert response.status_code == 200, response.text
    return response.json()


def titles(body):
    return [item["title"] for item in body["items"]]


def test_agenda_separa_faixas_e_ordena_por_vencimento_entre_salas(client):
    primeira = room(client, "Sala A")
    segunda = room(client, "Sala B")
    put_task(client, primeira, "TSK-depois", "Depois", "2026-07-20")
    put_task(client, primeira, "TSK-sem", "Sem data", None)
    put_task(client, segunda, "TSK-proxima", "Próxima", "2026-07-08")
    put_task(client, segunda, "TSK-hoje", "Hoje", "2026-07-06")
    put_task(client, segunda, "TSK-vencida", "Vencida", "2026-07-03")

    body = agenda(client)

    assert titles(body) == ["Vencida", "Hoje", "Próxima", "Depois", "Sem data"]
    assert [item["band"] for item in body["items"]] == ["vencidas", "hoje", "proximos", "depois", "sem_vencimento"]
    assert body["counts"] == {"vencidas": 1, "hoje": 1, "proximos": 1, "depois": 1, "sem_vencimento": 1}
    vencida = body["items"][0]
    assert vencida["process"] == segunda and vencida["process_title"] == "Sala B"
    assert vencida["process_number"] is None
    assert vencida["overdue"] is True and vencida["soon"] is True


def test_agenda_deixa_de_fora_propostas_concluidas_e_canceladas(client):
    pid = room(client, "Sala C")
    put_task(client, pid, "TSK-aberta", "Aberta", "2026-07-08")
    put_task(client, pid, "TSK-proposta", "Proposta", "2026-07-03", status="proposta")
    put_task(client, pid, "TSK-concluida", "Concluída", "2026-07-03", status="concluída")
    put_task(client, pid, "TSK-cancelada", "Cancelada", "2026-07-03", status="cancelada")

    body = agenda(client)

    assert titles(body) == ["Aberta"]
    assert body["counts"] == {**ZERO, "proximos": 1}


def test_sala_de_outra_equipe_fica_fora(client):
    minha = room(client, "Sala da equipe")
    alheia = room(client, "Sala da diretoria", actor="ricardo", members=["ricardo"])
    put_task(client, minha, "TSK-minha", "Minha tarefa", "2026-07-08")
    put_task(client, alheia, "TSK-alheia", "Tarefa alheia", "2026-07-03")

    assert titles(agenda(client, "mariana")) == ["Minha tarefa"]
    # Ricardo tem process:all e vê as duas salas.
    assert set(titles(agenda(client, "ricardo"))) == {"Minha tarefa", "Tarefa alheia"}


def test_sala_em_segredo_so_aparece_para_quem_pode_ver(client):
    sigilosa = room(client, "Sala em segredo", actor="ricardo", members=["mariana"], secret=True)
    put_task(client, sigilosa, "TSK-sigilo", "Prazo sigiloso", "2026-07-08")

    assert "Prazo sigiloso" in titles(agenda(client, "mariana"))  # membro da equipe
    assert "Prazo sigiloso" in titles(agenda(client, "ricardo"))  # process:all
    assert "Prazo sigiloso" not in titles(agenda(client, "felipe"))  # fora da equipe, sem process:all


def test_mine_mantem_so_as_tarefas_do_responsavel(client):
    pid = room(client, "Sala da equipe", members=["felipe"])
    for title, owner in [("Da Mariana", "mariana"), ("Do Felipe", "felipe"), ("Sem responsável", None)]:
        response = client.post(f"/api/processes/{pid}/tasks", headers=token("mariana"),
                               json={"title": title, "start": "2026-07-06", "amount": 2, "unit": "dias corridos",
                                     "owner": owner})
        assert response.status_code == 201, response.text

    assert len(agenda(client, "mariana")["items"]) == 3
    only_mine = agenda(client, "mariana", mine=True)
    assert titles(only_mine) == ["Da Mariana"]
    # 6/7 + 2 dias corridos = 8/7 (quarta), dentro do horizonte de 13/7.
    assert only_mine["items"][0]["due"] == "2026-07-08" and only_mine["items"][0]["band"] == "proximos"
    assert titles(agenda(client, "felipe", mine=True)) == ["Do Felipe"]


def test_agenda_sem_tarefas_devolve_todas_as_faixas_zeradas(client):
    assert agenda(client) == {"items": [], "counts": ZERO}
