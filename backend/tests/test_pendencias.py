"""Pendências da sala (`processes.pendencias`, exposta em GET /api/processes/{id} e, resumida, em GET /api/processes):
sem IA e sem rede. Dados sintéticos:
a sala de exemplo completa. A data de referência é 6/7/2026, então uma tarefa aberta com início em junho já está
vencida."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, processes as cases
from backend.app.main import create_app
from backend.app.store import Store

ORDER = ["prazo_vencido", "peca_nao_conferida", "tese_sem_resposta", "propostas", "consistencia_desatualizada",
         "ficha_incompleta"]
ANSWER = "A multa não é abusiva, pactuada entre empresas."
DRAFT = "Tese em rascunho sem confirmação."


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_DATE", "2026-07-06")
    engine = create_engine(f"sqlite:///{tmp_path / 'pendencias.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def sample(client):
    """Sala de exemplo completa: inicial, contestação, réplica e decisão, com cliente e ficha (dados sintéticos)."""
    room = client.post("/api/processes/sample?completo=true").json()
    return room["id"], {d["piece"]: d["id"] for d in room["case_documents"]}


def complete(client, pid):
    """Fecha o que a demonstração deixa em aberto: ficha sem prazo nem responsável, e as propostas de prazo que o
    próprio exemplo cria a partir das decisões."""
    response = client.patch(f"/api/processes/{pid}", json={"profile": {"no_deadline": True, "owner": "mariana"}})
    assert response.status_code == 200, response.text
    with client.engine.begin() as conn:
        s = Store(conn)
        for task in s.all("case_tasks"):
            if task.get("process") == pid and task.get("status") == "proposta":
                s.drop("case_tasks", task["id"])


def drop_reply(client, pid, docs):
    """Tira a réplica dos autos: a contestação fica sem resposta do cliente, e a tese da parte contrária, alegada."""
    response = client.delete(f"/api/processes/{pid}/documents/{docs['réplica']}")
    assert response.status_code == 200, response.text


def pendencias(client, pid):
    with client.engine.begin() as conn:
        s = Store(conn)
        return cases.pendencias(s, s.get("processes", pid))


def item(client, pid, code):
    return next((p for p in pendencias(client, pid) if p["code"] == code), None)


def lista(client, actor="mariana"):
    return client.get("/api/processes", headers={"Authorization": "Bearer " + auth.issue(actor)}).json()


def na_lista(client, pid, actor="mariana"):
    return next(row["pendencias"] for row in lista(client, actor) if row["id"] == pid)


def put_task(client, pid, task_id, due, status="aberta"):
    """Grava tarefa direto no banco de teste, com vencimento explícito."""
    row = {"process": pid, "title": f"Tarefa {task_id}", "kind": "prazo", "start": None, "amount": None, "unit": None,
           "due": due, "computed": None, "origin": {"type": "manual", "ref": None}, "owner": None, "status": status,
           "created": "2026-06-01", "actor": "mariana"}
    with client.engine.begin() as conn:
        Store(conn).put("case_tasks", task_id, **row)


def first_section(client, doc_id):
    with client.engine.begin() as conn:
        return next(iter(Store(conn).get("documents", doc_id)["sections"]))


def add_thesis(client, pid, doc_id, side, kind, text):
    response = client.post(f"/api/processes/{pid}/arguments", json={
        "document": doc_id, "section": first_section(client, doc_id), "side": side, "kind": kind, "text": text})
    assert response.status_code == 201, response.text
    return response.json()


def test_sala_sem_pendencias_devolve_lista_vazia(client):
    pid, docs = sample(client)
    complete(client, pid)
    detail = client.get(f"/api/processes/{pid}").json()
    assert detail["readiness"]["done"] == detail["readiness"]["total"]
    assert pendencias(client, pid) == []
    assert detail["pendencias"] == []


def test_prazo_vencido_conta_so_tarefas_abertas_vencidas(client):
    pid, _ = sample(client)
    complete(client, pid)
    put_task(client, pid, "TSK-vencida", "2026-07-03")
    put_task(client, pid, "TSK-concluida", "2026-07-03", status="concluída")
    put_task(client, pid, "TSK-futura", "2026-07-20")
    assert item(client, pid, "prazo_vencido") == {
        "code": "prazo_vencido", "label": "Prazos vencidos", "count": 1, "tab": "prazos", "ids": ["TSK-vencida"]}


def test_peca_nao_conferida_aponta_as_pecas_sem_revisao(client):
    pid, docs = sample(client)
    complete(client, pid)
    response = client.patch(f"/api/processes/{pid}/documents/{docs['petição inicial']}", json={"reviewed": False})
    assert response.status_code == 200, response.text
    assert item(client, pid, "peca_nao_conferida") == {
        "code": "peca_nao_conferida", "label": "Peças não conferidas", "count": 1, "tab": "painel",
        "ids": [docs["petição inicial"]]}


def test_tese_sem_resposta_da_parte_contraria(client):
    pid, docs = sample(client)
    complete(client, pid)
    client.patch(f"/api/processes/{pid}", json={"client_side": "Polo ativo"})
    drop_reply(client, pid, docs)
    answer = add_thesis(client, pid, docs["contestação"], "Polo passivo", "direito", ANSWER)
    assert item(client, pid, "tese_sem_resposta") == {
        "code": "tese_sem_resposta", "label": "Teses sem resposta", "count": 1, "tab": "teses", "ids": [answer["id"]]}


def test_propostas_somam_tarefas_e_teses_a_confirmar(client):
    pid, docs = sample(client)
    complete(client, pid)
    draft = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", DRAFT)
    assert client.patch(f"/api/arguments/{draft['id']}", json={"confirmed": False}).status_code == 200
    put_task(client, pid, "TSK-proposta", "2026-07-20", status="proposta")
    found = item(client, pid, "propostas")
    assert found["tab"] == "prazos"
    assert found["count"] == len(found["ids"])
    assert {"TSK-proposta", draft["id"]} <= set(found["ids"])


def test_consistencia_desatualizada_quando_as_pecas_mudaram(client):
    pid, _ = sample(client)
    complete(client, pid)
    with client.engine.begin() as conn:
        cases.save(Store(conn), pid, consistency_outdated=True)
    assert item(client, pid, "consistencia_desatualizada") == {
        "code": "consistencia_desatualizada", "label": "Consistência desatualizada", "count": 1, "tab": "analises",
        "ids": []}


def test_ficha_incompleta_lista_os_itens_do_checklist_por_fazer(client):
    pid = client.post("/api/processes/rooms", json={"title": "Sala nova"}).json()["id"]
    detail = client.get(f"/api/processes/{pid}").json()
    pending = [i["key"] for i in detail["readiness"]["items"] if not i["done"]]
    assert pending
    assert item(client, pid, "ficha_incompleta") == {
        "code": "ficha_incompleta", "label": "Ficha incompleta", "count": len(pending), "tab": "painel",
        "ids": pending}


def test_pendencias_seguem_a_ordem_de_gravidade(client):
    pid, docs = sample(client)
    complete(client, pid)
    client.patch(f"/api/processes/{pid}", json={"client_side": "Polo ativo"})
    client.patch(f"/api/processes/{pid}/documents/{docs['petição inicial']}", json={"reviewed": False})
    drop_reply(client, pid, docs)
    add_thesis(client, pid, docs["contestação"], "Polo passivo", "direito", ANSWER)
    draft = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", DRAFT)
    client.patch(f"/api/arguments/{draft['id']}", json={"confirmed": False})
    put_task(client, pid, "TSK-vencida", "2026-07-03")
    put_task(client, pid, "TSK-proposta", "2026-07-20", status="proposta")
    with client.engine.begin() as conn:
        cases.save(Store(conn), pid, consistency_outdated=True)
    codes = [p["code"] for p in pendencias(client, pid)]
    assert codes == ORDER
    assert codes.index("prazo_vencido") < codes.index("peca_nao_conferida")


def test_get_processo_devolve_pendencias_ao_lado_de_situation_e_readiness(client):
    pid, docs = sample(client)
    client.patch(f"/api/processes/{pid}/documents/{docs['petição inicial']}", json={"reviewed": False})
    response = client.get(f"/api/processes/{pid}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert {"situation", "readiness", "pendencias"} <= body.keys()
    assert body["pendencias"] == pendencias(client, pid)
    assert {"code", "label", "count", "tab", "ids"} == set(body["pendencias"][0])
    assert body["pendencias"][0]["code"] == "peca_nao_conferida"


def test_lista_traz_os_mesmos_codigos_e_contagens_do_detalhe_em_cada_sala(client):
    pid, docs = sample(client)
    complete(client, pid)
    client.patch(f"/api/processes/{pid}/documents/{docs['petição inicial']}", json={"reviewed": False})
    put_task(client, pid, "TSK-vencida", "2026-07-03")
    nova = client.post("/api/processes/rooms", json={"title": "Sala nova"}).json()["id"]
    rows = {row["id"]: row["pendencias"] for row in lista(client)}
    assert rows[pid] and rows[nova]
    for room_id in (pid, nova):
        detail = client.get(f"/api/processes/{room_id}").json()
        assert [(p["code"], p["count"]) for p in rows[room_id]] == [
            (p["code"], p["count"]) for p in detail["pendencias"]]


def test_itens_da_lista_trazem_so_code_label_count_e_tab(client):
    pid, docs = sample(client)
    client.patch(f"/api/processes/{pid}/documents/{docs['petição inicial']}", json={"reviewed": False})
    sala = na_lista(client, pid)
    assert sala
    for found in sala:
        assert set(found) == {"code", "label", "count", "tab"}


def test_sala_que_o_ator_nao_ve_fica_fora_da_lista(client):
    pid, _ = sample(client)
    assert pid in [row["id"] for row in lista(client)]
    assert pid not in [row["id"] for row in lista(client, "felipe")]


def test_sala_sem_pendencias_traz_lista_vazia_na_listagem(client):
    pid, _ = sample(client)
    complete(client, pid)
    assert pendencias(client, pid) == []
    assert na_lista(client, pid) == []
