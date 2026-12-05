"""Prazos processuais, monitor DataJud, notificações por webhook, delegação de aprovação e exportações (DOCX, CSV)."""
import io
from datetime import date

import httpx
from docx import Document

from backend.app import auth, datajud, notify, prazos
from backend.app.store import MAIN

CONTRACT = (
    "# Contrato de hospedagem\n\n"
    "## Cláusula 4 · Multa\n"
    "Pela inexecução, a contratada pagará multa de 12% do valor do contrato.\n\n"
    "## Cláusula 6 · Incidentes\n"
    "Incidentes de segurança com dados pessoais serão comunicados em 36 horas.\n\n"
    "## Cláusula 5 · Anexo\n"
    "Integra este contrato o anexo de proteção de dados pessoais.\n"
)
CONFIRMED = {"penalty": 12, "annex": True, "incident": 36, "value": 2000000, "months": 24,
             "encryption": True, "access": True, "owner": True, "technology": True,
             "infrastructure": True, "personal": True}
EXCEPTION = {"contract": MAIN, "limit": 10, "justification": "Fornecedor estratégico, pedido dentro do teto."}


def token(actor):
    return {"Authorization": "Bearer " + auth.issue(actor)}


def new_version(client):
    """Documento importado, extração confirmada e nova versão do contrato (revisão refeita)."""
    doc = client.post("/api/documents/upload", files={"file": ("contrato.md", CONTRACT.encode("utf-8"), "text/markdown")}).json()["id"]
    record = client.post(f"/api/contracts/{MAIN}/extractions", json={"document": doc}).json()
    response = client.post(f"/api/contracts/{MAIN}/versions", json={"extraction": record["id"], "fields": CONFIRMED})
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------- prazos (CPC arts. 219, 220 e 224)

def test_business_day_deadline_skips_weekends(app_client):
    # Publicação sexta-feira 04/12/2026: contagem começa na segunda; 10 dias úteis vencem em 18/12.
    result = app_client.get("/api/prazos", params={"publicacao": "2026-12-04", "prazo": 10}).json()
    assert result["vencimento"] == "2026-12-18" and result["unidade"] == "úteis"
    assert result["inicio"] == "2026-12-05"


def test_recess_suspends_business_day_counting(app_client):
    # Publicação em 18/12: recesso de 20/12 a 20/1 suspende a contagem; o 1º dia útil é 21/01/2027.
    result = app_client.get("/api/prazos", params={"publicacao": "2026-12-18", "prazo": 1}).json()
    assert result["vencimento"] == "2027-01-21" and result["dias_em_recesso"] > 0


def test_calendar_days_on_a_weekend_move_to_the_next_business_day(app_client):
    # 01/12 + 4 dias corridos = sábado 05/12; prorroga para segunda 07/12.
    result = app_client.get("/api/prazos", params={"publicacao": "2026-12-01", "prazo": 4, "unidade": "dias corridos"}).json()
    assert result["vencimento"] == "2026-12-07" and "prorrogado" in result["regra"]


def test_unknown_deadline_unit_is_refused(app_client):
    response = app_client.get("/api/prazos", params={"publicacao": "2026-12-04", "prazo": 3, "unidade": "semanas"})
    assert response.status_code == 422


def test_local_holiday_extends_the_count(monkeypatch):
    # Publicação 30/11/2026 (segunda): 10 dias úteis vencem em 14/12; com feriado local em 02/12, em 15/12.
    monkeypatch.setattr(prazos, "local_holidays", lambda: {"TJSP": {date(2026, 12, 2)}})
    result = prazos.deadline(date(2026, 11, 30), 10, "dias úteis", "tjsp")
    assert result["vencimento"] == "2026-12-15" and result["feriados_excluidos"] == ["2026-12-02"]


# ---------------------------------------------------------------- DataJud

def movement_body():
    return {"hits": {"hits": [{"_source": {"movimentos": [
        {"dataHora": "2026-12-01T09:00:00", "nome": "Juntada de petição"},
        {"dataHora": "2026-11-20T10:00:00", "nome": "Conclusos para despacho"}]}}]}}


def test_datajud_is_blocked_without_key_or_approval(app_client, monkeypatch):
    item = app_client.post("/api/processes/sample").json()
    assert app_client.post(f"/api/processes/{item['id']}/datajud").status_code == 503  # sem DATAJUD_API_KEY
    monkeypatch.setenv("DATAJUD_API_KEY", "chave-publica-de-teste")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    response = app_client.post(f"/api/processes/{item['id']}/datajud")
    assert response.status_code == 503 and "LEXGRAPH_APPROVED_PROVIDERS" in response.json()["detail"]


def test_datajud_alerts_only_new_movements(app_client, monkeypatch):
    monkeypatch.setenv("DATAJUD_API_KEY", "chave-publica-de-teste")
    seen = []

    def fetch(number, court, key):
        seen.append((number, key))
        return movement_body()

    monkeypatch.setattr(datajud, "fetch", fetch)
    item = app_client.post("/api/processes/sample").json()
    first = app_client.post(f"/api/processes/{item['id']}/datajud")
    assert first.status_code == 200, first.text
    checked = first.json()["datajud"]
    assert checked["total"] == 2 and len(checked["new"]) == 2
    assert any(a["kind"] == "movimentação_nova" for a in first.json()["alerts"])
    assert seen[0][1] == "chave-publica-de-teste"  # a chave segue só para o cabeçalho da consulta
    second = app_client.post(f"/api/processes/{item['id']}/datajud").json()
    assert second["datajud"]["new"] == []  # mesmos movimentos: nenhum alerta novo
    transmissions = app_client.get("/api/governance/transmissions").json()
    assert any(t["provider"] == "datajud" for t in transmissions)


def test_datajud_error_is_reported_without_losing_the_process(app_client, monkeypatch):
    monkeypatch.setenv("DATAJUD_API_KEY", "chave-publica-de-teste")

    def fail(number, court, key):
        raise datajud.DataJudError("DataJud respondeu HTTP 503.")

    monkeypatch.setattr(datajud, "fetch", fail)
    item = app_client.post("/api/processes/sample").json()
    response = app_client.post(f"/api/processes/{item['id']}/datajud")
    assert response.status_code == 502 and "HTTP 503" in response.json()["detail"]
    assert app_client.get(f"/api/processes/{item['id']}").status_code == 200


# ---------------------------------------------------------------- notificações por webhook

def test_webhook_receives_the_notice_and_the_send_is_logged(app_client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_WEBHOOK_URL", "https://hooks.exemplo.test/lexgraph")
    sent = []

    def post(url, **kwargs):
        sent.append(kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(notify.httpx, "post", post)
    app_client.headers.update(token("ricardo"))
    assert app_client.post("/api/exceptions", json=EXCEPTION).status_code == 200
    assert sent and MAIN in sent[0]["text"] and set(sent[0]) == {"text"}
    hook = [t for t in app_client.get("/api/governance/transmissions").json() if t["provider"] == "webhook"]
    assert hook and hook[0]["status"] == "enviada" and hook[0]["masked"] == 0


def test_webhook_failure_is_recorded_and_does_not_break_the_operation(app_client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_WEBHOOK_URL", "https://hooks.exemplo.test/lexgraph")

    def unreachable(url, **kwargs):
        raise httpx.ConnectError("sem rede", request=httpx.Request("POST", url))

    monkeypatch.setattr(notify.httpx, "post", unreachable)
    app_client.headers.update(token("ricardo"))
    assert app_client.post("/api/exceptions", json=EXCEPTION).status_code == 200
    hook = [t for t in app_client.get("/api/governance/transmissions").json() if t["provider"] == "webhook"]
    assert hook and hook[0]["status"] == "falha"


def test_without_webhook_url_nothing_is_sent(app_client, monkeypatch):
    calls = []
    monkeypatch.setattr(notify.httpx, "post", lambda *a, **k: calls.append(1))
    app_client.headers.update(token("ricardo"))
    assert app_client.post("/api/exceptions", json=EXCEPTION).status_code == 200
    assert calls == []


# ---------------------------------------------------------------- delegação de aprovação

def test_delegated_approval_needs_an_active_delegation(app_client):
    new_version(app_client)  # valor de 2 milhões: a aprovação financeira fica pendente nesta versão
    app_client.headers.update(token("felipe"))
    assert app_client.post("/api/approvals", json={"contract": MAIN, "field": "finance"}).status_code == 403

    app_client.headers.update(token("andre"))  # só o titular (André) delega a aprovação financeira
    delegation = app_client.post("/api/delegations", json={"to": "felipe", "field": "finance"})
    assert delegation.status_code == 200, delegation.text
    assert app_client.post("/api/delegations", json={"to": "andre", "field": "finance"}).status_code == 422
    app_client.headers.update(token("felipe"))
    approved = app_client.post("/api/approvals", json={"contract": MAIN, "field": "finance"})
    assert approved.status_code == 200, approved.text
    assert any(a["field"] == "finance" and a["delegated_from"] == "andre" for a in app_client.get("/api/approvals").json())

    app_client.headers.update(token("andre"))  # revogada, a delegação deixa de valer para a próxima versão
    revoked = app_client.delete(f"/api/delegations/{delegation.json()['id']}")
    assert revoked.status_code == 200 and revoked.json()["active"] is False
    app_client.headers.update(token("mariana"))  # só Mariana registra versões
    new_version(app_client)
    app_client.headers.update(token("felipe"))
    assert app_client.post("/api/approvals", json={"contract": MAIN, "field": "finance"}).status_code == 403


def test_only_the_holder_can_delegate(app_client):
    app_client.headers.update(token("felipe"))
    assert app_client.post("/api/delegations", json={"to": "camila", "field": "finance"}).status_code == 403


# ---------------------------------------------------------------- DOCX: parecer e redline

def test_opinion_and_redline_are_docx_with_citations(app_client):
    new_version(app_client)  # a multa de 12% contraria a regra vigente (máximo de 10%)

    opinion = app_client.get(f"/api/contracts/{MAIN}/opinion.docx")
    assert opinion.status_code == 200
    assert opinion.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument")
    parecer = Document(io.BytesIO(opinion.content))
    assert parecer.paragraphs[0].text == f"Parecer · {MAIN}"
    assert parecer.core_properties.author == "LexGraph"
    statuses = {row.cells[0].text: row.cells[1].text for row in parecer.tables[0].rows[1:]}
    assert statuses.get("Multa contratual") == "NÃO CONFORME"

    redline = app_client.get(f"/api/contracts/{MAIN}/redline.docx", params={"rule": "RULE-001"})
    assert redline.status_code == 200, redline.text
    runs = [run for paragraph in Document(io.BytesIO(redline.content)).paragraphs for run in paragraph.runs]
    assert any(run.font.strike and "12%" in run.text for run in runs)  # o que sai
    assert any(run.font.underline and "excederá" in run.text for run in runs)  # o que entra


# ---------------------------------------------------------------- CSV da trilha de auditoria

def test_audit_export_is_csv_with_actor_and_type(app_client):
    app_client.headers.update(token("ricardo"))
    assert app_client.post("/api/exceptions", json=EXCEPTION).status_code == 200
    response = app_client.get("/api/audit/export")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    lines = response.content.decode("utf-8-sig").splitlines()
    assert lines[0] == "id;data;tipo;entidade;ator;detalhe"
    assert any(";Exceção aprovada;" in line and ";ricardo;" in line for line in lines[1:])
