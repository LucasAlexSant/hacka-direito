import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app.main import create_app
from backend.app.store import MAIN, Store


@pytest.fixture
def graph_client(tmp_path):
    db = create_engine(f"sqlite:///{tmp_path / 'graph.sqlite'}")
    with TestClient(create_app(db)) as client:
        yield client, db
    db.dispose()


def test_document_graph_links_exact_mentions_to_source_pages(graph_client):
    client, db = graph_client
    document_id = "UP-documento"
    sections = {
        "Página 1": "Versões NotDataCloud, CloudBridgeSaaS e CTR-2026-0420.",
        "Página 2": "Pesquisa sobre DATACLOUD, contrato CTR‑2026–042.",
        "Página 3": "Conferência da DataCloud por Andre\nLima.",
    }
    with db.begin() as connection:
        store = Store(connection)
        store.ingest(document_id, sections, title="Memo de acompanhamento", source="upload",
                     section_pages={section: page for page, section in enumerate(sections, 1)})
        store.node("risco-memo", "Risk", "Risco registrado no memorando")
        store.node("evidencia-memo", "Evidence", "Evidência na página 3", document=document_id)
        store.edge("risco-memo", "evidencia-memo", "RISK_SUPPORTED_BY_EVIDENCE", document_id, "Página 3")

    response = client.get("/api/graph", params={"root": document_id})
    assert response.status_code == 200
    graph = response.json()
    assert {node["id"] for node in graph["nodes"]} == {document_id, MAIN, "DataCloud", "andre"}
    edges = {edge["target"]: edge for edge in graph["edges"] if edge["source"] == document_id}
    supplier = edges["DataCloud"]
    assert (supplier["document"], supplier["section"], supplier["page"]) == (document_id, "Página 2", 2)
    assert supplier["mentions"] == [
        {"section": "Página 2", "excerpt": sections["Página 2"], "page": 2},
        {"section": "Página 3", "excerpt": sections["Página 3"], "page": 3},
    ]
    assert edges["andre"]["page"] == 3
    assert edges[MAIN]["page"] == 2

    path = client.get("/api/graph", params={"root": MAIN, "target": document_id, "depth": 1}).json()
    assert path["paths"][document_id] == [edges[MAIN]["id"]]
    assert path["edges"] == [edges[MAIN]]

    evidence = client.get("/api/graph", params={"root": "risco-memo"}).json()["edges"][0]
    assert (evidence["document"], evidence["section"], evidence["page"]) == (document_id, "Página 3", 3)
    assert evidence["excerpt"] == sections["Página 3"]
    assert evidence["mentions"] == []


def test_contract_node_opens_current_version_after_revision(graph_client):
    client, _ = graph_client
    assert client.get(f"/api/graph/entities/{MAIN}").json()["document"] == "DOC-010"
    response = client.post(f"/api/contracts/{MAIN}/versions", json={})
    assert response.status_code == 200

    detail = client.get(f"/api/graph/entities/{MAIN}").json()
    graph = client.get("/api/graph", params={"root": MAIN, "depth": 0}).json()
    assert detail["document"] == "DOC-010-R2"
    assert graph["nodes"] == [detail]
