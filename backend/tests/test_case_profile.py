"""Ficha do processo (fase U1): partes declaradas, validações, situação e checklist, peça conferida, consulta ao DataJud
sem criar sala, dados pessoais fora da IA e rótulo do grafo sem título livre."""
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, datajud, main, prazos, processes
from backend.app.main import create_app
from backend.app.store import ROOT

NUMBER = "1023456-79.2025.8.26.0100"
NEXORA = "Nexora Serviços Financeiros S.A."
DATACLOUD = "DataCloud Tecnologia Ltda."
CPF = "52998224725"  # dígitos verificadores válidos
CNPJ = "11.222.333/0001-81"  # dígitos verificadores válidos
FIXTURES = ROOT / "data/fixtures"


def token(actor):
    return {"Authorization": "Bearer " + auth.issue(actor)}


@pytest.fixture
def app_client(tmp_path):
    """Cliente sem acervo, autenticado como Mariana (criadora das salas)."""
    with TestClient(create_app(create_engine(f"sqlite:///{tmp_path / 'ficha.sqlite'}"))) as test:
        test.headers.update(token("mariana"))
        yield test


def upload(client, pid, name, **fields):
    """Anexa uma peça de exemplo à sala; campos vazios não são enviados, como no formulário."""
    data = {key: value for key, value in fields.items() if value}
    return client.post(f"/api/processes/{pid}/documents", data=data,
                       files={"file": (name, (FIXTURES / name).read_bytes(), "text/markdown")})


def test_cria_sala_com_ficha_partes_equipe_e_prazo(app_client):
    response = app_client.post("/api/processes/rooms", json={
        "number": NUMBER,
        "parties": [{"name": NEXORA, "side": "Polo ativo", "role": "Autora", "doc": CNPJ, "client": True,
                     "counsel": "Dra. Helena Souza, OAB/SP 123456"},
                    {"name": DATACLOUD, "side": "Polo passivo", "role": "Ré"}],
        "profile": {"area": "empresarial", "phase": "saneamento", "court_unit": "2ª Vara Empresarial de São Paulo",
                    "value": 1250000, "objective": "Afastar a multa de 20%; aceitar acordo até R$ 200 mil",
                    "owner": "mariana"},
        "members": ["ricardo"],
        "deadline": {"title": "Réplica", "start": "2026-12-04", "amount": 15, "unit": "dias úteis", "owner": "mariana"},
    })
    assert response.status_code == 201, response.text
    room = response.json()
    assert room["profile"]["phase"] == "saneamento" and room["profile"]["owner"] == "mariana"
    assert set(room["members"]) == {"mariana", "ricardo"}
    nexora = next(p for p in room["parties"] if p["name"] == NEXORA)
    assert nexora["sources"] == ["informado"] and nexora["client"] is True and nexora["cnpj"] == CNPJ
    assert room["client"] == {"side": "Polo ativo", "party": NEXORA}
    assert room["title"] == f"{NEXORA} × {DATACLOUD}"
    [task] = app_client.get(f"/api/processes/{room['id']}/tasks").json()
    assert task["status"] == "aberta" and task["due"]
    assert room["situation"]["next_task"]["id"] == task["id"]
    assert room["readiness"]["done"] == 7 and room["readiness"]["total"] == 9


def test_parte_informada_aparece_sem_peca_e_mescla_com_extraida(app_client):
    room = app_client.post("/api/processes/rooms", json={
        "number": NUMBER, "parties": [{"name": NEXORA, "side": "Polo ativo", "client": True}]}).json()
    added = upload(app_client, room["id"], "processo-exemplo.md").json()
    detail = app_client.get(f"/api/processes/{room['id']}").json()
    nexoras = [p for p in detail["parties"] if "nexora" in p["name"].lower()]
    assert len(nexoras) == 1
    assert "informado" in nexoras[0]["sources"] and added["added"] in nexoras[0]["sources"]
    assert added["added"] in nexoras[0]["documents"]


def test_conflito_de_polo_gera_alerta(app_client):
    room = app_client.post("/api/processes/rooms", json={
        "number": NUMBER, "parties": [{"name": NEXORA, "side": "Polo ativo", "client": True},
                                      {"name": DATACLOUD, "side": "Polo ativo"}]}).json()
    upload(app_client, room["id"], "processo-exemplo.md")
    detail = app_client.get(f"/api/processes/{room['id']}").json()
    alerts = [a for a in detail["alerts"] if a["kind"] == "polo_divergente"]
    assert len(alerts) == 1 and alerts[0]["level"] == "média"
    assert DATACLOUD in alerts[0]["title"] and "Polo passivo" in alerts[0]["title"]
    datacloud = next(p for p in detail["parties"] if p["name"] == DATACLOUD)
    assert datacloud["side"] == "Polo ativo"


def test_validacoes_da_ficha(app_client):
    refused = [
        {"parties": [{"name": NEXORA, "side": "Polo ativo", "doc": "529.982.247-26"}]},  # CPF com dígito errado
        {"parties": [{"name": NEXORA, "side": "Polo ativo", "doc": "11.222.333/0001-82"}]},  # CNPJ com dígito errado
        {"parties": [{"name": DATACLOUD, "side": "Polo passivo", "client": True}], "client_side": "Polo ativo"},
        {"profile": {"provision": 1000}},  # provisão sem classificação de risco
        {"profile": {"contracts": ["CTR-0000-000"]}},  # contrato que não existe
        {"profile": {"owner": "felipe"}},  # responsável fora da equipe
        {"profile": {"filed": "2099-01-01"}},  # data de distribuição no futuro
    ]
    for body in refused:
        response = app_client.post("/api/processes/rooms", json={"title": "Validação", **body})
        assert response.status_code == 422, (body, response.text)
        assert response.json()["detail"]
    assert app_client.get("/api/processes").json() == []
    assert processes.valid_cpf(CPF) and not processes.valid_cpf("52998224726")
    assert processes.valid_cnpj("11222333000181") and not processes.valid_cnpj("11222333000182")


def test_valor_e_classe_informados_prevalecem(app_client):
    room = app_client.post("/api/processes/rooms", json={
        "number": NUMBER,
        "profile": {"value": 1250000, "classe": "Ação de Cobrança", "sources": {"value": "informado"}}}).json()
    upload(app_client, room["id"], "processo-exemplo-inicial.md")
    detail = app_client.get(f"/api/processes/{room['id']}").json()
    assert detail["value"] == {"amount": 1250000.0, "text": "R$ 1.250.000,00", "source": "informado"}
    assert detail["classe"] == "Ação de Cobrança"


def test_conferencia_de_cnj_nao_revela_sala_alheia(app_client):
    room = app_client.post("/api/processes/rooms", json={"number": NUMBER}).json()
    mine = app_client.get("/api/processes/cnj", params={"number": NUMBER}).json()
    assert mine["room"] == {"id": room["id"], "title": room["title"], "visible": True}
    app_client.headers.update(token("felipe"))
    other = app_client.get("/api/processes/cnj", params={"number": NUMBER}).json()
    assert other["room"] == {"visible": False}
    assert app_client.get("/api/processes/cnj", params={"number": "abc"}).status_code == 422


def test_consulta_datajud_preenche_sem_criar_sala(app_client, monkeypatch):
    monkeypatch.setenv("DATAJUD_API_KEY", "chave-de-teste")
    body = {"hits": {"hits": [{"_source": {
        "numeroProcesso": "10234567920258260100", "classe": {"nome": "Procedimento Comum Cível"},
        "assuntos": [{"nome": "Multa contratual"}], "orgaoJulgador": {"nome": "2ª Vara Empresarial"},
        "dataAjuizamento": "20250120120000", "grau": "G1", "nivelSigilo": 0,
        "movimentos": [{"dataHora": "20250120120000", "nome": "Distribuído"},
                       {"dataHora": "20250306100000", "nome": "Juntada de contestação"}]}}]}}
    urls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return body

    def fake_post(url, **_kwargs):
        urls.append(url)
        return Response()

    monkeypatch.setattr(datajud.httpx, "post", fake_post)
    found = app_client.post("/api/processes/lookup", json={"number": NUMBER})
    assert found.status_code == 200, found.text
    data = found.json()
    assert data["classe"] == "Procedimento Comum Cível" and data["court_unit"] == "2ª Vara Empresarial"
    assert data["filed"] == "2025-01-20" and data["subjects"] == ["Multa contratual"]
    assert data["movements"] == 2 and data["last_movement"] == {"date": "2025-03-06", "name": "Juntada de contestação"}
    assert urls and urls[0].endswith("/api_publica_tjsp/_search")
    assert app_client.get("/api/processes").json() == []
    transmissions = app_client.get("/api/governance/transmissions").json()
    assert any(t.get("purpose") == "pré-cadastro DataJud" for t in transmissions)


def test_consulta_datajud_bloqueada_da_503(app_client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    response = app_client.post("/api/processes/lookup", json={"number": NUMBER})
    assert response.status_code == 503
    assert app_client.get("/api/processes/cnj", params={"number": NUMBER}).json()["datajud"] is False


def test_objetivo_e_dados_pessoais_na_ia(app_client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "chave-de-teste")
    captured = []

    def fake_synthesize(task, date_, documents, **options):
        captured.append({"documents": documents, **options})
        return {"status": "generated", "answer": "Resumo sem citações.", "sources": [], "provider": "neuralake",
                "model": "teste", "grounding": 1.0}

    monkeypatch.setattr(main, "synthesize", fake_synthesize)
    room = app_client.post("/api/processes/rooms", json={
        "number": NUMBER,
        "parties": [{"name": NEXORA, "side": "Polo ativo", "client": True},
                    {"name": DATACLOUD, "side": "Polo passivo"},
                    {"name": "Carlos Eduardo Lima", "side": "Polo passivo", "doc": CPF,
                     "counsel": "Dra. Helena Souza, OAB/SP 123456"}],
        "profile": {"objective": "Afastar a multa de 20% e aceitar acordo até R$ 200 mil", "objective_ai": False,
                    "risk": "possível", "provision": 50000}}).json()
    upload(app_client, room["id"], "processo-exemplo.md")
    assert app_client.post(f"/api/processes/{room['id']}/analyze", json={"mode": "resumo"}).status_code == 200
    payload = json.dumps(captured[-1]["facts"], ensure_ascii=False)
    assert "Afastar a multa" not in payload
    assert CPF not in payload and "529.982.247" not in payload
    assert "Helena" not in payload and "123456" not in payload
    assert "provision" not in captured[-1]["facts"]["ficha_do_caso"] and "50000" not in payload
    assert any("Helena Souza" in name for name in captured[-1]["names"])
    assert "Carlos Eduardo Lima" in captured[-1]["names"]

    app_client.patch(f"/api/processes/{room['id']}", json={"profile": {"objective_ai": True}})
    assert app_client.post(f"/api/processes/{room['id']}/analyze", json={"mode": "resumo"}).status_code == 200
    facts = captured[-1]["facts"]
    assert facts["ficha_do_caso"]["objective"] == "Afastar a multa de 20% e aceitar acordo até R$ 200 mil"
    assert CPF not in json.dumps(facts) and "Helena" not in json.dumps(facts)


def test_situacao_e_checklist(app_client):
    room = app_client.post("/api/processes/sample?completo=true").json()
    assert room["situation"]["phase_hint"] is None and room["situation"]["phase"] == "saneamento"
    assert room["situation"]["last_event"] is not None
    future = app_client.post(f"/api/processes/{room['id']}/tasks", json={
        "title": "Réplica", "kind": "prazo", "start": "2026-12-04", "amount": 15, "unit": "dias úteis"}).json()
    detail = app_client.get(f"/api/processes/{room['id']}").json()
    assert detail["situation"]["next_task"]["id"] == future["id"]
    assert detail["situation"]["next_task"]["business_days"] > 0
    overdue = app_client.post(f"/api/processes/{room['id']}/tasks", json={
        "title": "Intimação antiga", "kind": "prazo", "start": "2026-11-20", "amount": 5}).json()
    detail = app_client.get(f"/api/processes/{room['id']}").json()
    assert detail["situation"]["next_task"]["id"] == overdue["id"]
    assert detail["situation"]["next_task"]["overdue"] is True
    assert detail["situation"]["next_task"]["business_days"] < 0


def test_peca_conferida(app_client):
    room = app_client.post("/api/processes/rooms", json={"title": "Peças"}).json()
    added = upload(app_client, room["id"], "processo-exemplo.md").json()
    doc = next(d for d in app_client.get(f"/api/processes/{room['id']}").json()["case_documents"]
               if d["id"] == added["added"])
    assert doc["reviewed"] is False
    edited = app_client.patch(f"/api/processes/{room['id']}/documents/{doc['id']}",
                              json={"piece": "contestação", "side": "Polo passivo", "filed": "2025-03-06",
                                    "reviewed": False})
    assert edited.status_code == 200
    assert next(d for d in edited.json()["case_documents"] if d["id"] == doc["id"])["reviewed"] is False
    confirmed = app_client.patch(f"/api/processes/{room['id']}/documents/{doc['id']}", json={})
    assert next(d for d in confirmed.json()["case_documents"] if d["id"] == doc["id"])["reviewed"] is True

    other = app_client.post("/api/processes/rooms", json={"title": "Peça completa"}).json()
    full = upload(app_client, other["id"], "processo-exemplo-inicial.md", piece="petição inicial",
                  side="Polo ativo", filed="2025-01-20").json()
    row = next(d for d in full["case_documents"] if d["id"] == full["added"])
    assert row["reviewed"] is True


def test_rotulo_do_grafo_nao_usa_titulo_livre(app_client):
    room = app_client.post("/api/processes/rooms", json={"title": "Fulano × Beltrano"}).json()
    entity = app_client.get(f"/api/graph/entities/{room['id']}").json()
    assert entity["label"] == f"Sala {room['id'][-6:]}" and "Fulano" not in entity["label"]


def test_listagem_ordena_por_prazo(app_client):
    overdue = app_client.post("/api/processes/rooms", json={"title": "Sala vencida"}).json()["id"]
    app_client.post(f"/api/processes/{overdue}/tasks", json={
        "title": "Vencida", "kind": "prazo", "start": "2026-11-20", "amount": 5})
    soon = app_client.post("/api/processes/rooms", json={"title": "Sala com prazo"}).json()["id"]
    app_client.post(f"/api/processes/{soon}/tasks", json={
        "title": "Três dias úteis", "kind": "prazo", "start": "2026-12-04", "amount": 3})
    plain = app_client.post("/api/processes/rooms", json={"title": "Sala sem prazo"}).json()["id"]
    rows = app_client.get("/api/processes").json()
    assert [row["id"] for row in rows] == [overdue, soon, plain]
    by_id = {row["id"]: row for row in rows}
    assert by_id[soon]["due_soon"] is True and by_id[soon]["next_due"]
    assert by_id[plain]["next_due"] is None and by_id[plain]["due_soon"] is False
    assert all("phase" in row and "updated" in row for row in rows)


def test_amostra_completa_preenche_a_ficha(app_client):
    room = app_client.post("/api/processes/sample?completo=true").json()
    assert room["profile"]["area"] == "empresarial" and room["profile"]["phase"] == "saneamento"
    assert room["profile"]["risk"] == "possível" and room["profile"]["owner"] == "mariana"
    assert room["profile"]["contracts"] == ["CTR-2026-042"]
    assert room["profile"]["objective"].startswith("Receber a cláusula penal")
    assert room["client"]["side"] == "Polo ativo" and room["client"]["party"] == NEXORA
    declared = {p["name"]: p for p in room["declared_parties"]}
    assert declared[NEXORA]["client"] is True and declared[DATACLOUD]["side"] == "Polo passivo"


def test_parte_cliente_sem_parties_vira_parte_declarada(app_client):
    room = app_client.post("/api/processes/rooms", json={"title": "Compatível", "client_side": "Polo passivo",
                                                         "client_party": "Ré Exemplo Ltda."}).json()
    assert room["client"] == {"side": "Polo passivo", "party": "Ré Exemplo Ltda."}
    [party] = room["declared_parties"]
    assert party["side"] == "Polo passivo" and party["client"] is True


def test_business_days_between_recesso_e_feriado():
    assert prazos.business_days_between(date(2026, 12, 4), date(2026, 12, 9)) == 3
    assert prazos.business_days_between(date(2026, 12, 9), date(2026, 12, 4)) == -3
    assert prazos.business_days_between(date(2026, 12, 18), date(2027, 1, 5)) == 0  # recesso de 20/12 a 20/1
    assert prazos.business_days_between(date(2026, 4, 20), date(2026, 4, 21)) == 0  # Tiradentes
    assert prazos.business_days_between(date(2026, 4, 20), date(2026, 4, 22)) == 1
    assert prazos.business_days_between(date(2026, 12, 5), date(2026, 12, 5)) == 0

