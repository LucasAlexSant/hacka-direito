import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth
from backend.app.main import create_app


@pytest.fixture(autouse=True)
def without_corpus(monkeypatch):
    # Os testes de remoção não dependem do acervo normativo importado na máquina.
    monkeypatch.setenv("LEXGRAPH_CORPUS", "")


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}"))) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        yield test


def upload(client, name="nota.md", body="# Nota\n\nTexto da nota interna.\n"):
    response = client.post("/api/documents/upload", files={"file": (name, body.encode("utf-8"), "text/markdown")})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_uploaded_document_is_removed_from_the_acervo(client):
    doc = upload(client)
    assert doc in [d["id"] for d in client.get("/api/documents").json()]
    assert client.delete(f"/api/documents/{doc}").json() == {"id": doc, "removed": True}
    assert client.get(f"/api/documents/{doc}").status_code == 404
    assert doc not in [d["id"] for d in client.get("/api/documents").json()]
    assert "Documento removido" in str(client.get("/api/audit").json())


def test_base_documents_are_kept(client):
    assert client.delete("/api/documents/DOC-007").status_code == 409
    assert client.get("/api/documents/DOC-007").status_code == 200


def test_process_removal_takes_its_piece_with_it(client):
    pid = client.post("/api/processes/sample").json()["id"]
    doc = client.get(f"/api/processes/{pid}").json()["documents"][0]
    assert client.delete(f"/api/processes/{pid}").json() == {"id": pid, "removed": True}
    assert client.get(f"/api/processes/{pid}").status_code == 404
    assert client.get(f"/api/documents/{doc}").status_code == 404
    assert pid not in [p["id"] for p in client.get("/api/processes").json()]


def test_removing_a_process_piece_keeps_the_room(client):
    # Na sala, remover uma peça tira só a peça; a sala continua, com os agregados recalculados.
    pid = client.post("/api/processes/sample").json()["id"]
    doc = client.get(f"/api/processes/{pid}").json()["documents"][0]
    assert client.delete(f"/api/documents/{doc}").status_code == 200
    room = client.get(f"/api/processes/{pid}")
    assert room.status_code == 200 and room.json()["documents"] == []
    assert client.get(f"/api/documents/{doc}").status_code == 404
    assert pid in [p["id"] for p in client.get("/api/processes").json()]


def test_removing_unknown_items_returns_not_found(client):
    assert client.delete("/api/documents/UP-inexistente").status_code == 404
    assert client.delete("/api/processes/PROC-inexistente").status_code == 404
