from hashlib import sha256

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app.main import create_app
from backend.app.store import MAIN, ROOT, Store, originals


@pytest.fixture
def db(tmp_path):
    return create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as test:
        yield test


def post(client, path, data=None, status=200):
    result = client.post("/api" + path, json=data or {})
    assert result.status_code == status, result.text
    return result.json()


def check(client, id=MAIN):
    result = post(client, f"/contracts/{id}/review")
    return {f["field"]: f for f in result["findings"]}


def grant(client, actor="ricardo", status=200):
    return post(client, "/exceptions", {"actor": actor, "contract": MAIN, "limit": 12,
                 "justification": "Fornecedor estratégico. O limite de 20% foi recusado."}, status)


def revise(client):
    return post(client, f"/contracts/{MAIN}/versions")


def test_policy_v4_precedes_v3_and_draft(client):
    rules = client.get("/api/rules").json()
    penalty, = [r for r in rules if r["field"] == "penalty"]
    assert penalty["expected"] == 10 and penalty["document"] == "DOC-002"
    assert client.get("/api/policies/DOC-003").json()["status"] == "minuta"
    assert client.get("/api/policies/DOC-001").json()["status"] == "substituída"


def test_initial_review_and_evidence(client):
    items = check(client)
    for field in ("penalty", "annex", "incident"):
        assert items[field]["status"] == "NÃO CONFORME"
    for field in ("finance", "privacy", "security"):
        assert items[field]["status"] == "PENDENTE"
    for f in items.values():
        for e in client.get(f"/api/findings/{f['id']}/evidence").json():
            doc = client.get("/api/documents/" + e["document"]).json()
            assert doc["sections"][e["section"]] == e["excerpt"]


def test_historical_exception_and_teams(client):
    result = post(client, "/context/retrieve", {"task": "Por que a exceção anterior da DataCloud não se aplica?"})
    assert result["valid_exceptions"] == []
    assert result["inapplicable_exceptions"][0]["contract"] == "CTR-2024-017"
    assert client.get("/api/documents/DOC-008").json()["authority"] == 1
    teams = post(client, "/context/retrieve", {"task": "O Teams constitui aprovação formal?"})
    assert "opinião informal" in teams["answer"]
    assert check(client)["penalty"]["status"] == "NÃO CONFORME"


def test_roles_limit_scope_and_revision(client):
    grant(client, actor="mariana", status=403)
    grant(client)
    assert check(client)["penalty"]["status"] == "NÃO CONFORME"
    revise(client)
    items = check(client)
    assert items["penalty"]["status"] == "EXCEÇÃO APROVADA"
    assert items["incident"]["status"] == items["annex"]["status"] == "CONFORME"
    assert items["finance"]["status"] == "PENDENTE"
    assert all(e["contract"] != MAIN for e in post(client, "/context/retrieve",
        {"contract": "CTR-2026-038", "task": ""})["valid_exceptions"])
    versions = client.get(f"/api/contracts/{MAIN}/versions").json()
    assert [v["fields"]["penalty"] for v in versions] == [20, 12]
    assert client.get("/api/documents/DOC-010").json()["sections"]["6"].find("72 horas") >= 0


def test_finding_explanation_uses_current_evidence_without_canned_text(client, monkeypatch):
    from backend.app import main

    calls = []
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")

    def generate(task, date, sources, key, *, facts):
        calls.append((facts, sources))
        citation = next(iter(facts["authorizations"]), sources[0]["id"])
        return {"status": "generated", "answer": f"Texto do modelo [{citation}]", "sources": [citation]}

    monkeypatch.setattr(main, "synthesize", generate)
    original = check(client)["penalty"]
    post(client, f"/findings/{original['id']}/explain")
    approval = grant(client)
    post(client, f"/findings/{original['id']}/explain", status=409)
    current = next(f for f in approval["review"]["findings"] if f["field"] == "penalty")
    post(client, f"/findings/{current['id']}/explain")
    revised = next(f for f in revise(client)["findings"] if f["field"] == "penalty")
    result = post(client, f"/findings/{revised['id']}/explain")
    assert result["answer"].startswith("Texto do modelo")
    assert [facts["status"] for facts, _ in calls] == ["NÃO CONFORME", "NÃO CONFORME", "EXCEÇÃO APROVADA"]
    assert not calls[0][0]["authorizations"]["DOC-007"]["valid_for_contract"]
    assert not calls[1][0]["authorizations"][approval["document"]]["covers_clause_value"]
    assert calls[2][0]["authorizations"][approval["document"]]["covers_clause_value"]
    assert all("explanation" not in facts and "recommendation" not in facts for facts, _ in calls)
    assert all("Fornecedor estratégico" not in source["content"] for _, sources in calls for source in sources)


def test_approval_flow(client):
    grant(client)
    revise(client)
    post(client, "/approvals", {"actor": "mariana", "contract": MAIN, "field": "finance"}, 403)
    for i, (field, actor) in enumerate([("finance", "andre"), ("privacy", "beatriz"), ("security", "camila")]):
        result = post(client, "/approvals", {"actor": actor, "contract": MAIN, "field": field})
        assert result["ready"] is (i == 2)
    assert client.get(f"/api/contracts/{MAIN}").json()["status"] == "em revisão"
    assert any("formalização" in d["title"] for d in client.get("/api/decisions").json())


def test_graph_paths(client):
    result = client.get(f"/api/graph?root={MAIN}&target=DOC-007&depth=4").json()
    assert result["paths"]["DOC-007"]
    assert any(e["type"] == "CONTRACT_WITH_SUPPLIER" for e in result["edges"])
    assert all(e["source"] and e["target"] for e in result["edges"])


def test_impact_and_publication(client):
    grant(client)
    revise(client)
    preview = post(client, "/impact/preview")
    rows = {r["supplier"]: r for r in preview["rows"]}
    assert len(rows) == 5 and all(r["contract"] != "CTR-2024-017" for r in rows.values())
    assert not rows["InfraTech"]["affected"]
    assert rows["CloudBridge"]["affected"] and rows["CloudBridge"]["penalty"] == 9
    assert rows["SecureNet"]["affected"] and rows["NovaStack"]["exception"]
    assert preview["affected"] == 4
    post(client, "/policies/DOC-003/publish", {"actor": "ricardo"})
    penalty, = [r for r in client.get("/api/rules").json() if r["field"] == "penalty"]
    assert penalty["expected"] == 8
    assert client.get("/api/policies/DOC-002").json()["status"] == "substituída"
    assert {t["supplier"] for t in post(client, "/impact/analyze")["tasks"]} == {"CloudBridge", "DataCloud", "NovaStack"}
    assert all(e["status"] == "aprovada" for e in client.get("/api/exceptions").json())
    assert check(client)["penalty"]["status"] == "EXCEÇÃO APROVADA"


def test_persistence_and_reset(db):
    with TestClient(create_app(db)) as client:
        grant(client)
        revise(client)
    db.dispose()
    with TestClient(create_app(db)) as client:
        assert len(client.get("/api/exceptions").json()) == 3
        assert client.get(f"/api/contracts/{MAIN}").json()["version"]["number"] == 2
        post(client, "/demo/reset", {"confirm": False}, 400)
        post(client, "/demo/reset", {"confirm": True})
        assert len(client.get("/api/exceptions").json()) == 2
        assert client.get(f"/api/contracts/{MAIN}").json()["version"]["number"] == 1


def test_upload_and_benchmark(client):
    result = client.post("/api/documents/upload", files={"file": ("../memo.md", "## Contexto\nDataCloud", "text/markdown")})
    assert result.status_code == 200
    doc = result.json()
    assert doc["title"] == "memo.md" and doc["sections"]["1 · Contexto"] == "DataCloud"
    assert client.get("/api/documents?q=DataCloud").json()
    evaluation = post(client, "/evaluation/run", {"k": 5})
    assert len(evaluation["rows"]) == 20
    assert all(len(row["documents"]) <= 5 and 0 <= row["precision"] <= 1 for row in evaluation["rows"])
    assert client.get("/api/evaluation/results").json()["k"] == 5


def test_text_original_survives_restart_and_is_removed_by_reset(db):
    payload = b"\xef\xbb\xbfDataCloud\r\nCTR-2026-042\r\n"
    with TestClient(create_app(db)) as client:
        result = client.post("/api/documents/upload", files={"file": ("anotação.txt", payload, "text/plain")})
        assert result.status_code == 200, result.text
        document = result.json()
        original = document["original"]
        assert original["filename"] == "anotação.txt"
        assert original["sha256"] == sha256(payload).hexdigest()
        assert original["kind"] == "upload"
    db.dispose()
    with TestClient(create_app(db)) as client:
        detail = client.get(f"/api/documents/{document['id']}").json()
        assert detail["original"] == original
        file = client.get(original["download_url"])
        assert file.content == payload
        assert file.headers["content-disposition"] == "attachment; filename*=UTF-8''anota%C3%A7%C3%A3o.txt"
        post(client, "/demo/reset", {"confirm": True})
        assert client.get(original["url"]).status_code == 404
    with db.begin() as conn:
        assert Store(conn).original(document["id"]) is None


def test_fixture_source_and_legacy_document_on_existing_database(db):
    with TestClient(create_app(db)):
        with db.begin() as conn:
            store = Store(conn)
            fixture = store.get("documents", "DOC-010")
            store.put("documents", "UP-legacy", title="contrato.txt", sections=fixture["sections"],
                      content=fixture["content"], source="upload", type="Desconhecido",
                      status="classificação pendente", metadata={"format": ".txt", "bytes": 42})
            originals.drop(conn)
    with TestClient(create_app(db)) as client:
        doc = client.get("/api/documents/UP-legacy").json()
        assert doc["title"] == "contrato.txt" and doc["original"] is None
        assert client.get("/api/documents/UP-legacy/original").status_code == 404
        fixture = client.get("/api/documents/DOC-010").json()["original"]
        assert fixture["kind"] == "fixture"
        assert client.get(fixture["url"]).content == (ROOT / "data/fixtures/documents.json").read_bytes()


def test_query_always_generates_and_excludes_uploads(client, monkeypatch):
    from backend.app import generation

    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    client.post("/api/documents/upload", files={"file": ("privado.txt", "DataCloud marcador privado", "text/plain")})
    requests = []

    def respond(url, **kwargs):
        import httpx
        requests.append(kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "model": "text", "choices": [{"message": {"content": "A exceção é específica (DOC‑007) e a política exige aprovação [DOC‑002 4.3]."}}],
        })

    monkeypatch.setattr(generation.httpx, "post", respond)
    task = {"task": "Qual multa pode ser aplicada ao novo contrato da DataCloud? marcador privado"}
    result = post(client, "/context/query", task)
    assert result["answer"].startswith("A exceção é específica")
    assert result["sources"] == ["DOC-007", "DOC-002"]
    assert {d["id"] for d in result["documents"]} == {"DOC-007", "DOC-002"}
    import json
    sent = json.loads(requests[0]["messages"][1]["content"])
    assert set(sent) == {"question", "reference_date", "sources"}
    assert {"DOC-002", "DOC-007", "DOC-010"} <= set(sent["sources"])
    assert all(set(doc) == {"title", "status", "text"} for doc in sent["sources"].values())
    assert all(id.startswith("DOC-") for id in sent["sources"])
    assert not any("marcador privado" in doc["text"] for doc in sent["sources"].values())


def test_privacy_query_uses_current_contract_version(client, monkeypatch):
    from backend.app import main

    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    sent = {}

    def capture(task, date, documents, key):
        sent.update({doc["id"]: doc for doc in documents})
        return {"status": "generated", "answer": "Avaliação pendente. [DOC-005]", "sources": ["DOC-005"]}

    monkeypatch.setattr(main, "synthesize", capture)
    task = {"task": "Quais são os riscos relacionados à proteção de dados?"}
    post(client, "/context/query", task)
    assert "72 horas" in sent["DOC-010"]["content"] and sent["DOC-010"]["status"] == "versão contratual atual"
    revise(client)
    sent.clear()
    post(client, "/context/query", task)
    assert set(sent) == {"DOC-010-R2", "DOC-004", "DOC-005"}
    assert sent["DOC-010-R2"]["status"] == "versão contratual atual"
    assert "DOC-010" not in sent
    assert "24 horas" in sent["DOC-010-R2"]["content"]


def test_query_reports_provider_failure_without_local_answer(client, monkeypatch):
    from backend.app import main

    task = {"task": "Qual política está vigente?"}
    monkeypatch.setenv("NEURALAKE_API_KEY", "")
    assert set(post(client, "/context/query", task, 503)) == {"detail"}
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setattr(main, "synthesize", lambda *_: {"status": "unavailable"})
    assert set(post(client, "/context/query", task, 502)) == {"detail"}


def test_query_stream_sends_real_graph_path_before_answer(client, monkeypatch):
    import json
    from backend.app import main

    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setattr(main, "synthesize", lambda *_: {
        "status": "generated", "answer": "Autorização histórica. [DOC-007]", "sources": ["DOC-007"],
    })
    response = client.post("/api/context/query/stream", json={
        "task": "Qual multa pode ser aplicada ao novo contrato da DataCloud?", "contract": MAIN,
    })
    assert response.status_code == 200
    context, answer = map(json.loads, response.text.splitlines())
    assert context["type"] == "context" and answer["type"] == "answer"
    source = next(doc for doc in context["documents"] if doc["id"] == "DOC-007")
    assert [step["id"] for step in source["steps"]] == ["DataCloud", "DOC-007"]
    assert [step["type"] for step in source["steps"]] == ["CONTRACT_WITH_SUPPLIER", "DOCUMENT_MENTIONS"]
    assert "Vínculo registrado com o contrato ou o fornecedor" in source["selection_reasons"]
    assert set(context["payload"]["sources"]) == {doc["id"] for doc in context["documents"]}
    original = client.get("/api/documents/DOC-007").json()
    assert context["payload"]["sources"]["DOC-007"]["text"] == original["content"][:2800]
    assert answer["answer"]["documents"] == [source]

