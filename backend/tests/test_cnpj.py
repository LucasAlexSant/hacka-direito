"""Situação cadastral de partes pela BrasilAPI: sem provedor aprovado não sai nada; só o CNPJ é consultado; situação
irregular vira alerta na sala; falha de rede não derruba a sala."""
import pytest

from backend.app import cnpj as cnpjlib
from backend.app import processes

CNPJ = "11.222.333/0001-81"  # dígitos verificadores válidos (conferidos em test_valid_example_is_really_valid)


def declare_company(client, room_id):
    response = client.put(f"/api/processes/{room_id}/parties", json={"parties": [
        {"name": "Empresa Exemplo Comércio Ltda", "side": "Polo passivo", "doc": CNPJ},
        {"name": "Fulano de Tal", "side": "Polo ativo", "doc": "529.982.247-25", "client": True}]})
    assert response.status_code == 200
    return response.json()


def approve(monkeypatch):
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake,datajud,brasilapi")


def test_valid_example_is_really_valid():
    assert processes.valid_cnpj(cnpjlib.digits(CNPJ))


def test_without_approved_provider_nothing_leaves(app_client, monkeypatch):
    room = app_client.post("/api/processes/sample").json()
    called = []
    monkeypatch.setattr(cnpjlib, "fetch", lambda cnpj: called.append(cnpj) or {})
    response = app_client.post(f"/api/processes/{room['id']}/cnpj")
    assert response.status_code == 503 and "BrasilAPI" in response.json()["detail"]
    assert called == []


def test_only_the_cnpj_is_sent_and_irregular_company_becomes_alert(app_client, monkeypatch):
    approve(monkeypatch)
    room = app_client.post("/api/processes/sample").json()
    declare_company(app_client, room["id"])
    sent = []

    def fetch(cnpj):
        sent.append(cnpj)
        return {"razao_social": "EMPRESA EXEMPLO COMERCIO LTDA", "descricao_situacao_cadastral": "BAIXADA",
                "data_situacao_cadastral": "2019-03-10"}

    monkeypatch.setattr(cnpjlib, "fetch", fetch)
    response = app_client.post(f"/api/processes/{room['id']}/cnpj")
    assert response.status_code == 200
    assert sent == ["11222333000181"]  # só o CNPJ, sem nome, CPF nem texto da peça
    alerts = [a for a in response.json()["alerts"] if a["kind"] == "cnpj_irregular"]
    assert len(alerts) == 1 and alerts[0]["level"] == "alta"
    assert "Empresa Exemplo Comércio Ltda" in alerts[0]["title"] and "baixada" in alerts[0]["title"]
    transmissions = app_client.get("/api/governance/transmissions").json()
    assert any(t["provider"] == "brasilapi" and t["status"] == "ok" for t in transmissions)


def test_regular_company_leaves_no_alert_and_network_failure_is_reported(app_client, monkeypatch):
    approve(monkeypatch)
    room = app_client.post("/api/processes/sample").json()
    declare_company(app_client, room["id"])
    monkeypatch.setattr(cnpjlib, "fetch", lambda cnpj: {"descricao_situacao_cadastral": "ATIVA"})
    response = app_client.post(f"/api/processes/{room['id']}/cnpj")
    assert response.status_code == 200
    assert not [a for a in response.json()["alerts"] if a["kind"] == "cnpj_irregular"]

    def offline(cnpj):
        raise cnpjlib.CnpjError("BrasilAPI indisponível.")

    monkeypatch.setattr(cnpjlib, "fetch", offline)
    failed = app_client.post(f"/api/processes/{room['id']}/cnpj")
    assert failed.status_code == 502 and "indisponível" in failed.json()["detail"]
    # A sala continua inteira: a consulta que falhou não apaga o último resultado gravado.
    assert app_client.get(f"/api/processes/{room['id']}").status_code == 200


def test_room_without_company_cnpj_is_refused(app_client, monkeypatch):
    approve(monkeypatch)
    room = app_client.post("/api/processes/sample").json()
    app_client.put(f"/api/processes/{room['id']}/parties", json={"parties": [
        {"name": "Fulano de Tal", "side": "Polo ativo", "doc": "529.982.247-25", "client": True}]})
    response = app_client.post(f"/api/processes/{room['id']}/cnpj")
    assert response.status_code == 409


@pytest.mark.parametrize("situation, level", [("INAPTA", "média"), ("SUSPENSA", "média"), ("NULA", "alta"),
                                              ("ATIVA", None), ("", None)])
def test_alert_levels_follow_receita_situation(situation, level):
    checks = {"11222333000181": {"cnpj": "11222333000181", "situacao": situation or None, "razao_social": "X Ltda",
                                 "checked": "2026-12-05"}}
    alerts = cnpjlib.alerts(checks, [{"name": "Empresa", "cnpj": CNPJ}])
    assert (alerts[0]["level"] if alerts else None) == level
