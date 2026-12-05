"""Sessão, permissões e governança de provedores externos."""
import json
import time

import httpx

from backend.app import auth, consistency, governance, jev, llm, permissions
from backend.app.generation import synthesize
from backend.app.store import MAIN



def token(actor="mariana"):
    return {"Authorization": "Bearer " + auth.issue(actor)}


def grant_body(**extra):
    body = {"contract": MAIN, "limit": 12, "justification": "Fornecedor estratégico. O limite de 20% foi recusado."}
    return {**body, **extra}


def test_requests_without_session_are_refused(app_client):
    app_client.headers.clear()
    assert app_client.post("/api/exceptions", json=grant_body()).status_code == 401
    assert app_client.get("/api/auth/me").status_code == 401


def test_every_api_route_requires_a_session_except_entry_and_health(app_client):
    # Leitura também exige sessão: contratos, governança e auditoria não se abrem sem token.
    app_client.headers.clear()
    for path in ("/api/contracts", "/api/governance/transmissions", "/api/audit", "/api/audit/export", "/api/jobs/JOB-x"):
        assert app_client.get(path).status_code == 401, path
    assert app_client.get("/api/health").status_code == 200
    assert app_client.get("/api/auth/profiles").status_code == 200
    assert app_client.post("/api/auth/login", json={"profile": "mariana"}).status_code == 200


def test_forged_and_expired_tokens_are_refused(app_client):
    forged = auth.issue("ricardo")[:-4] + "AAAA"
    expired = auth.issue("ricardo", now=int(time.time()) - 2 * auth.TTL_SECONDS)
    for value in (forged, expired, "lixo"):
        app_client.headers.update({"Authorization": "Bearer " + value})
        assert app_client.get("/api/auth/me").status_code == 401


def test_actor_comes_from_the_token_not_the_body(app_client):
    # O corpo diz "ricardo", mas o token é de Mariana, que não tem alçada para conceder exceção.
    result = app_client.post("/api/exceptions", json={**grant_body(), "actor": "ricardo"})
    assert result.status_code == 403
    app_client.headers.update(token("ricardo"))
    assert app_client.post("/api/exceptions", json={**grant_body(), "actor": "mariana"}).status_code == 200
    audit = app_client.get("/api/audit", params={"type": "Exceção aprovada"}).json()
    assert audit and all(event["actor"] == "ricardo" for event in audit)


def test_delete_requires_permission(app_client):
    doc = app_client.post("/api/documents/upload", files={"file": ("nota.md", b"# Nota\n\nTexto.\n", "text/markdown")}).json()["id"]
    app_client.headers.update(token("felipe"))
    assert app_client.delete(f"/api/documents/{doc}").status_code == 403
    app_client.headers.update(token("mariana"))
    assert app_client.delete(f"/api/documents/{doc}").status_code == 200


def test_reset_is_restricted_to_its_permission(app_client):
    app_client.headers.update(token("mariana"))
    assert app_client.post("/api/demo/reset", json={"confirm": True}).status_code == 403


def test_login_issues_a_session_for_a_known_profile_only(app_client):
    app_client.headers.clear()
    response = app_client.post("/api/auth/login", json={"profile": "andre"})
    assert response.status_code == 200
    body = response.json()
    assert body["actor"] == "andre" and "approval:finance" in body["permissions"]
    me = app_client.get("/api/auth/me", headers={"Authorization": "Bearer " + body["token"]}).json()
    assert me["name"] == "André Lima" and me["department"] == "Financeiro"
    assert app_client.post("/api/auth/login", json={"profile": "ninguem"}).status_code == 404


def test_demo_login_can_be_switched_off(app_client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_DEMO_LOGIN", "0")
    app_client.headers.clear()
    assert app_client.post("/api/auth/login", json={"profile": "ricardo"}).status_code == 404
    assert app_client.get("/api/auth/profiles").json() == []


def test_permissions_can_be_overridden_by_file(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "permissions.json").write_text(json.dumps({"felipe": ["document:delete"]}), encoding="utf-8")
    monkeypatch.setattr(permissions, "ROOT", tmp_path)
    permissions._override.cache_clear()
    assert "document:delete" in permissions.permissions("felipe")
    assert "contract:review" not in permissions.permissions("felipe")
    permissions._override.cache_clear()


def test_masking_removes_personal_data_and_party_names():
    text = "CPF 123.456.789-09, e-mail maria@exemplo.com.br, tel (11) 91234-5678. Autora: Maria de Souza."
    masked, count = governance.mask(text, ["Maria de Souza"])
    assert "123.456.789-09" not in masked and "maria@exemplo" not in masked and "91234-5678" not in masked
    assert "Maria de Souza" not in masked and count == 4
    payload, total = governance.mask_payload({"a": [text], "b": {"c": "CPF 123.456.789-09"}})
    assert "123.456" not in json.dumps(payload) and total == 4


def test_personal_names_skip_companies():
    parties = [{"name": "Maria de Souza", "cnpj": None}, {"name": "DataCloud Tecnologia Ltda.", "cnpj": None},
               {"name": "Banco Exemplo", "cnpj": "12.345.678/0001-90"}]
    assert governance.personal_names(parties) == ["Maria de Souza"]


def test_provider_without_approval_receives_nothing(app_client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "")
    sent = []
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: sent.append(1))
    response = app_client.post("/api/context/query", json={"task": "Qual política está vigente?"})
    assert response.status_code == 503 and "aprove" in response.json()["detail"]
    assert sent == []


def test_model_call_is_masked_and_recorded(monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    captured = []

    def respond(url, **kwargs):
        captured.append(kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "model": "text", "usage": {"prompt_tokens": 40, "completion_tokens": 9},
            "choices": [{"message": {"content": "A cláusula trata do tema [DOC-001 1]."}}]})

    monkeypatch.setattr(llm.httpx, "post", respond)
    documents = [{"id": "DOC-001", "title": "Nota", "status": "vigente",
                  "content": "Contato: 123.456.789-09 · Maria de Souza · maria@exemplo.com.br"}]
    result = synthesize("Qual cláusula trata do tema?", "2026-12-05", documents, names=["Maria de Souza"],
                        purpose="teste")
    sent = json.dumps(captured[0], ensure_ascii=False)
    assert "123.456.789-09" not in sent and "Maria de Souza" not in sent and "maria@exemplo" not in sent
    telemetry = result["telemetry"]
    assert telemetry["provider"] == "neuralake" and telemetry["masked"] == 3
    assert telemetry["prompt_tokens"] == 40 and telemetry["sha256"] and telemetry["prompt_version"] == llm.PROMPT_VERSION


def test_local_model_is_tried_first_and_falls_back(monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "local,neuralake")
    monkeypatch.setenv("LEXGRAPH_LLM_ORDER", "local,neuralake")
    monkeypatch.setenv("LEXGRAPH_LOCAL_LLM_URL", "http://127.0.0.1:9/v1/chat/completions")

    def respond(url, **kwargs):
        if "127.0.0.1" in url:
            raise httpx.ConnectError("sem servidor local", request=httpx.Request("POST", url))
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "model": "text", "choices": [{"message": {"content": "Resposta [DOC-001]."}}]})

    monkeypatch.setattr(llm.httpx, "post", respond)
    documents = [{"id": "DOC-001", "title": "Nota", "status": "vigente", "content": "Texto da nota."}]
    result = synthesize("Pergunta", "2026-12-05", documents)
    attempts = result["telemetry"]["attempts"]
    assert [a["provider"] for a in attempts] == ["local", "neuralake"]
    assert attempts[0]["status"] == "ConnectError" and attempts[1]["status"] == "ok"


def test_transmissions_are_listed_after_a_model_call(app_client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: httpx.Response(200, request=httpx.Request("POST", url), json={
        "model": "text", "choices": [{"message": {"content": "Política vigente [DOC-002 4.2]."}}]}))
    assert app_client.post("/api/context/query", json={"task": "Qual política está vigente?"}).status_code == 200
    sent = app_client.get("/api/governance/transmissions").json()
    assert sent and sent[0]["provider"] == "neuralake" and sent[0]["purpose"] == "consulta contextual"
    assert "DOC-002" in sent[0]["documents"]
    providers = app_client.get("/api/governance/providers").json()
    assert "neuralake" in providers["approved"]


def test_jev_is_blocked_until_its_provider_is_approved(monkeypatch):
    monkeypatch.setenv("LEXGRAPH_JEV", "1")
    monkeypatch.setenv("TYPESAFE_API_KEY", "chave-de-teste")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    called = []
    monkeypatch.setattr(jev, "ask", lambda *a: called.append(a))
    result = consistency.verify([{"id": "ARG-1", "lado": "acusação", "premissas": [{"texto": "x"}]}],
                                [{"id": "DOC-1", "title": "t", "status": "s", "content": "CPF 123.456.789-09"}])
    assert result["status"] == "bloqueada" and called == []


def test_jev_receives_masked_state(monkeypatch):
    monkeypatch.setenv("LEXGRAPH_JEV", "1")
    monkeypatch.setenv("TYPESAFE_API_KEY", "chave-de-teste")
    seen = {}

    def ask(state, questions, key):
        seen["state"] = state
        return {}

    monkeypatch.setattr(jev, "ask", ask)
    arguments = [{"id": "ARG-1", "lado": "acusação", "premissas": [{"texto": "Maria de Souza deve R$ 10."}]}]
    found = [{"id": "DOC-1", "title": "Peça", "status": "s", "content": "Autora Maria de Souza, CPF 123.456.789-09."}]
    consistency.verify(arguments, found, names=["Maria de Souza"])
    assert "123.456.789-09" not in seen["state"] and "Maria de Souza" not in seen["state"]
