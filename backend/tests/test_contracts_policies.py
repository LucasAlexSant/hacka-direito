"""Extração de campos contratuais, operadores do motor, políticas em formulário e alçada de exceções."""
import json

import httpx
import pytest

from backend.app import auth, extraction, generation, llm, permissions, rules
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


def token(actor):
    return {"Authorization": "Bearer " + auth.issue(actor)}


def upload_contract(client):
    response = client.post("/api/documents/upload", files={"file": ("contrato.md", CONTRACT.encode("utf-8"), "text/markdown")})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def propose(client, doc):
    response = client.post(f"/api/contracts/{MAIN}/extractions", json={"document": doc})
    assert response.status_code == 200, response.text
    return response.json()


def test_rule_extraction_proposes_fields_with_excerpts(app_client):
    record = propose(app_client, upload_contract(app_client))
    assert record["source"] == "regra" and record["status"] == "aguardando confirmação"
    fields = {f["field"]: f for f in record["fields"]}
    assert fields["penalty"]["value"] == 12 and fields["penalty"]["grounded"]
    assert fields["penalty"]["excerpt"].startswith("Pela inexecução") and fields["penalty"]["confidence"] == 0.6
    assert fields["incident"]["value"] == 36 and fields["annex"]["value"] is True
    assert "value" in record["missing"] and "penalty" not in record["missing"]


def test_confirmed_fields_create_the_version_and_run_the_review(app_client):
    doc = upload_contract(app_client)
    record = propose(app_client, doc)
    result = app_client.post(f"/api/contracts/{MAIN}/versions", json={"extraction": record["id"], "fields": CONFIRMED})
    assert result.status_code == 200, result.text
    findings = {f["field"]: f["status"] for f in result.json()["findings"]}
    # Regras vigentes do cenário: multa máxima 10%, incidente máximo 24 horas, anexo obrigatório com dados pessoais.
    assert findings["penalty"] == "NÃO CONFORME" and findings["incident"] == "NÃO CONFORME"
    assert findings["annex"] == "CONFORME"
    # A evidência cita a cláusula do documento importado de onde saiu o valor da multa.
    penalty = next(f for f in result.json()["findings"] if f["field"] == "penalty")
    assert "2 · Cláusula 4 · Multa" in {e["section"] for e in penalty["evidences"] if e["document"] == doc}
    versions = app_client.get(f"/api/contracts/{MAIN}/versions").json()
    assert [v["number"] for v in versions] == [1, 2] and versions[-1]["fields"]["penalty"] == 12
    assert versions[-1]["document"] == doc
    assert app_client.get(f"/api/extractions/{record['id']}").json()["status"] == "confirmada"
    again = app_client.post(f"/api/contracts/{MAIN}/versions", json={"extraction": record["id"], "fields": CONFIRMED})
    assert again.status_code == 409


def test_confirmation_rejects_bad_types_and_unknown_fields(app_client):
    record = propose(app_client, upload_contract(app_client))
    bad = app_client.post(f"/api/contracts/{MAIN}/versions", json={"extraction": record["id"], "fields": {"penalty": "muito"}})
    assert bad.status_code == 422
    unknown = app_client.post(f"/api/contracts/{MAIN}/versions", json={"extraction": record["id"], "fields": {"multa": 9}})
    assert unknown.status_code == 422
    # Nada entrou no motor: a extração segue pendente de confirmação.
    assert app_client.get(f"/api/extractions/{record['id']}").json()["status"] == "aguardando confirmação"


def test_extraction_needs_the_revise_permission(app_client):
    doc = upload_contract(app_client)
    app_client.headers.update(token("ricardo"))  # ricardo revisa, mas não recebe versões de contrato
    assert app_client.post(f"/api/contracts/{MAIN}/extractions", json={"document": doc}).status_code == 403


def test_model_excerpt_must_appear_in_the_section(monkeypatch):
    sections = {"4": "Pela inexecução, a multa é de 12% do valor do contrato."}
    reply = {}
    monkeypatch.setattr(generation, "chat", lambda messages, **options: reply["text"])

    reply["text"] = json.dumps({"campos": {"penalty": {"valor": 15, "confianca": 0.95, "secao": "4",
                                                       "trecho": "a multa é de 15%"}}})
    fabricated = extraction.model_proposals(sections, (), [])["penalty"]
    assert fabricated["value"] == 15 and fabricated["grounded"] is False and fabricated["excerpt"] is None
    assert fabricated["confidence"] == extraction.UNSUPPORTED_CAP

    reply["text"] = json.dumps({"campos": {"penalty": {"valor": 12, "confianca": 0.9, "secao": "4",
                                                       "trecho": "a multa é de 12% do valor do contrato"}}})
    supported = extraction.model_proposals(sections, (), [])["penalty"]
    assert supported["value"] == 12 and supported["grounded"] and supported["confidence"] == 0.9
    assert supported["source"] == "modelo"


def test_model_answer_that_is_not_json_falls_back_to_rules(monkeypatch, app_client):
    doc = upload_contract(app_client)
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: httpx.Response(
        200, request=httpx.Request("POST", url), json={"model": "text", "choices": [{"message": {"content": "Não sei."}}]}))
    record = propose(app_client, doc)
    assert record["source"] == "regra" and record["fields"]


def test_comparison_operators():
    assert rules.compare("between", 5, [1, 10]) and not rules.compare("between", 11, [1, 10])
    assert rules.compare("in", "BR", ["BR", "UE"]) and not rules.compare("in", "US", ["BR", "UE"])
    assert rules.compare("min", 24, 12) and not rules.compare("min", 6, 12)
    assert rules.compare("exists", "x", None) and not rules.compare("exists", "", None)
    assert rules.compare("regex", "CTR-2026-042", r"^CTR-\d{4}-\d{3}$")
    assert rules.compare("date_max", "2026-11-30", "2026-12-05") and not rules.compare("date_max", "2026-12-06", "2026-12-05")
    with pytest.raises(ValueError):
        rules.compare("parecido", 1, 1)


def draft_rule(**extra):
    return {"key": "RULE-001", "name": "Multa contratual", "field": "penalty", "operator": "max", "expected": 7,
            "department": "Diretoria jurídica", "section": "4", "clause": "4.2", "cap": 15,
            "authority": "Diretoria jurídica", "informal": True, **extra}


def test_draft_is_created_simulated_and_published_without_code(app_client):
    app_client.headers.update(token("ricardo"))
    draft = app_client.post("/api/policies/procurement/drafts", json={"label": "v6", "rules": [draft_rule()]})
    assert draft.status_code == 200, draft.text
    draft_id = draft.json()["id"]
    assert app_client.get(f"/api/policies/{draft_id}").json()["status"] == "minuta"

    simulation = app_client.post(f"/api/policies/{draft_id}/simulate").json()
    change = next(c for c in simulation["changes"] if c["name"] == "Multa contratual")
    assert change["old"] == 10 and change["new"] == 7  # vigente DOC-002 tem multa máxima de 10%
    assert simulation["affected"] >= 1 and all("contract" in row for row in simulation["rows"])
    assert app_client.get(f"/api/policies/{draft_id}").json()["status"] == "minuta"  # simular não publica

    published = app_client.post(f"/api/policies/{draft_id}/publish")
    assert published.status_code == 200, published.text
    penalty = next(r for r in app_client.get("/api/rules").json() if r["field"] == "penalty")
    assert penalty["expected"] == 7 and penalty["document"] == draft_id
    assert app_client.get("/api/policies/DOC-002").json()["status"] == "substituída"


def test_draft_rejects_invalid_requirements(app_client):
    app_client.headers.update(token("ricardo"))
    bad_between = draft_rule(operator="between", expected=5)
    assert app_client.post("/api/policies/procurement/drafts", json={"label": "v6", "rules": [bad_between]}).status_code == 422
    bad_regex = draft_rule(operator="regex", expected="(")
    assert app_client.post("/api/policies/procurement/drafts", json={"label": "v6", "rules": [bad_regex]}).status_code == 422
    app_client.headers.update(token("mariana"))  # mariana não tem policy:draft
    assert app_client.post("/api/policies/procurement/drafts", json={"label": "v6", "rules": [draft_rule()]}).status_code == 403


def test_exception_respects_the_rule_cap(app_client):
    app_client.headers.update(token("ricardo"))
    justification = "Fornecedor estratégico, pedido dentro da alçada."
    over = {"contract": MAIN, "limit": 20, "justification": justification}
    response = app_client.post("/api/exceptions", json=over)
    assert response.status_code == 422 and "teto de 15" in response.json()["detail"]
    assert app_client.post("/api/exceptions", json={**over, "limit": 15}).status_code == 200  # no teto, aceita
    unknown = {**over, "limit": 5, "rule": "RULE-999"}
    assert app_client.post("/api/exceptions", json=unknown).status_code == 422  # regra sem exceção


def test_exception_respects_the_rule_authority(app_client, monkeypatch):
    # Andre recebe a permissão de conceder exceções, mas a alçada da multa é da Diretoria jurídica.
    monkeypatch.setitem(permissions.DEFAULT, "andre", {"contract:review", "exception:grant"})
    app_client.headers.update(token("andre"))
    body = {"contract": MAIN, "limit": 12, "justification": "Fornecedor estratégico, pedido dentro do teto."}
    response = app_client.post("/api/exceptions", json=body)
    assert response.status_code == 403 and "Alçada" in response.json()["detail"]
