"""Visibilidade das salas fora do que a própria sala já protege: o grafo, a busca, o detalhe de nó e o painel de
base legal do contrato não podem revelar sala que o ator não vê (número, classe e valor da causa são dados dela)."""
from backend.app import auth
from backend.app.store import MAIN


def team():
    # Mariana criou a sala de exemplo, então está na equipe.
    return {"Authorization": "Bearer " + auth.issue("mariana")}


def outsider():
    # Felipe (Compras) não está na equipe e não tem process:all.
    return {"Authorization": "Bearer " + auth.issue("felipe")}


def test_graph_and_entities_hide_rooms_outside_the_team(app_client):
    room = app_client.post("/api/processes/sample", headers=team()).json()
    doc = next(d["id"] for d in room["case_documents"])
    everything = app_client.get("/api/graph", headers=outsider()).json()
    ids = {n["id"] for n in everything["nodes"]}
    assert room["id"] not in ids and doc not in ids
    assert not any(e["source"] in (room["id"], doc) or e["target"] in (room["id"], doc) for e in everything["edges"])
    assert room["id"] in {n["id"] for n in app_client.get("/api/graph", headers=team()).json()["nodes"]}
    assert app_client.get(f"/api/graph?root={room['id']}&depth=2", headers=outsider()).json()["nodes"] == []
    assert app_client.get(f"/api/graph/entities/{doc}", headers=outsider()).status_code == 404
    assert app_client.get(f"/api/graph/entities/{doc}", headers=team()).status_code == 200
    found = app_client.get("/api/graph/search", params={"q": room["number"]}, headers=outsider()).json()
    assert room["id"] not in {n["id"] for n in found}
    assert room["id"] in {n["id"] for n in app_client.get("/api/graph/search", params={"q": room["number"]},
                                                         headers=team()).json()}


def test_contract_legal_panel_hides_litigation_outside_the_team(app_client):
    room = app_client.post("/api/processes/sample", headers=team()).json()
    hidden = app_client.get(f"/api/contracts/{MAIN}/legal", headers=outsider()).json()
    assert all(p["id"] != room["id"] for p in hidden["processes"])
    assert all(a.get("process") != room["id"] for a in hidden["alerts"])
    shown = app_client.get(f"/api/contracts/{MAIN}/legal", headers=team()).json()
    assert any(p["id"] == room["id"] for p in shown["processes"])
