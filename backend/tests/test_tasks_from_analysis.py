"""Próximos passos viram propostas de tarefa (`tasks.from_analysis`, POST /api/processes/{id}/analyses/{aid}/tasks):
sem IA e sem rede. A análise é gravada direto no store; a sala é a de exemplo (dados sintéticos)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, processes as cases
from backend.app.main import create_app
from backend.app.store import Store

ANSWER = """### Próximos passos

1. **Juntar a procuração** atualizada até o prazo.
2. Impugnar a [contestação](https://exemplo.invalid) com `prova` nova.
3) Revisar o contrato de adesão.

Texto sem número que não vira tarefa.
"""


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'propostas.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def sample(client):
    """Sala de exemplo completa (dados sintéticos)."""
    return client.post("/api/processes/sample?completo=true").json()["id"]


def add_analysis(client, pid, answer=ANSWER, mode="providencias", aid="ANL-teste"):
    """Grava a análise direto no banco de teste, sem chamar IA."""
    with client.engine.begin() as conn:
        Store(conn).put("case_analyses", aid, process=pid, mode=mode, scope="todas", documents=[], snapshot=[],
                        result={"answer": answer, "sources": []}, actor="mariana", date="2026-07-06")
    return aid


def propose(client, pid, aid, actor="mariana"):
    return client.post(f"/api/processes/{pid}/analyses/{aid}/tasks",
                       headers={"Authorization": "Bearer " + auth.issue(actor)})


def analysis_tasks(client, pid):
    with client.engine.begin() as conn:
        return [t for t in Store(conn).all("case_tasks") if t.get("process") == pid
                and (t.get("origin") or {}).get("type") == "analise"]


def test_tres_itens_numerados_viram_tres_propostas_com_origem_analise(client):
    pid = sample(client)
    aid = add_analysis(client, pid)
    response = propose(client, pid, aid)
    assert response.status_code == 200, response.text
    created = response.json()
    assert [t["title"] for t in created] == [
        "Juntar a procuração atualizada até o prazo.",
        "Impugnar a contestação com prova nova.",
        "Revisar o contrato de adesão."]
    for number, task in enumerate(created, start=1):
        assert task["status"] == "proposta"
        assert task["origin"] == {"type": "analise", "ref": f"{aid}:{number}"}
    assert len(analysis_tasks(client, pid)) == 3


def test_repetir_a_chamada_nao_cria_tarefa_nova(client):
    pid = sample(client)
    aid = add_analysis(client, pid)
    assert len(propose(client, pid, aid).json()) == 3
    again = propose(client, pid, aid)
    assert again.status_code == 200, again.text
    assert again.json() == []
    assert len(analysis_tasks(client, pid)) == 3


def test_409_para_analise_de_outro_modo(client):
    pid = sample(client)
    aid = add_analysis(client, pid, mode="resumo")
    assert propose(client, pid, aid).status_code == 409
    assert analysis_tasks(client, pid) == []


def test_409_para_analise_sem_lista_numerada(client):
    pid = sample(client)
    aid = add_analysis(client, pid, answer="Providências em texto corrido, sem lista numerada.")
    assert propose(client, pid, aid).status_code == 409
    assert analysis_tasks(client, pid) == []


def test_404_para_analise_de_outra_sala_ou_inexistente(client):
    pid = sample(client)
    aid = add_analysis(client, pid)
    outra = client.post("/api/processes/rooms", json={"title": "Sala nova"}).json()["id"]
    assert propose(client, outra, aid).status_code == 404
    assert propose(client, pid, "ANL-inexistente").status_code == 404
    assert analysis_tasks(client, outra) == []
    assert analysis_tasks(client, pid) == []


def test_perfil_sem_process_write_recebe_403(client):
    pid = sample(client)
    aid = add_analysis(client, pid)
    with client.engine.begin() as conn:
        cases.save(Store(conn), pid, members=["mariana", "felipe"])
    assert propose(client, pid, aid, actor="felipe").status_code == 403
    assert analysis_tasks(client, pid) == []


def test_titulo_tem_no_maximo_160_caracteres_e_sem_marcacao(client):
    pid = sample(client)
    aid = add_analysis(client, pid, answer="1. **" + "x " * 200 + "**")
    [task] = propose(client, pid, aid).json()
    assert len(task["title"]) <= 160
    assert task["title"].startswith("x x") and "*" not in task["title"]


def test_propostas_aparecem_no_item_propostas_das_pendencias(client):
    pid = sample(client)
    aid = add_analysis(client, pid)
    created = {t["id"] for t in propose(client, pid, aid).json()}
    found = next(p for p in client.get(f"/api/processes/{pid}").json()["pendencias"] if p["code"] == "propostas")
    assert found["tab"] == "prazos"
    assert created <= set(found["ids"])
