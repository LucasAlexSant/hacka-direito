"""Relatório da sala em DOCX (GET /api/processes/{id}/relatorio.docx): lê situation, pendencias e tasks_of, sem IA e sem
rede. Sala de exemplo completa e sala criada à mão, com dados sintéticos; a data de referência é 6/7/2026.
"""
import io

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, llm
from backend.app import processes as cases
from backend.app.main import create_app
from backend.tests.test_hearing import scenario

HEADINGS = ["Ficha", "Situação", "Prazos abertos", "Pendências"]
NOTHING = "Nada pendente."


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_DATE", "2026-07-06")
    engine = create_engine(f"sqlite:///{tmp_path / 'room_report.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def report(client, pid, headers=None):
    """Parágrafos e títulos do DOCX devolvido e texto do rodapé. Confere que a resposta é 200 e um arquivo DOCX."""
    response = client.get(f"/api/processes/{pid}/relatorio.docx", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    document = Document(io.BytesIO(response.content))
    paragraphs = [p.text for p in document.paragraphs]
    headings = [p.text for p in document.paragraphs if p.style.name == "Heading 2"]
    footer = "\n".join(p.text for p in document.sections[0].footer.paragraphs)
    return paragraphs, headings, footer


def br(iso):
    return "/".join(reversed(iso.split("-")))


def test_relatorio_tem_titulo_quatro_secoes_prazo_aberto_e_pendencia(client, monkeypatch):
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: pytest.fail("o relatório não pode chamar a rede"))
    pid, _, _ = scenario(client)
    record = client.get(f"/api/processes/{pid}").json()
    created = client.post(f"/api/processes/{pid}/tasks", json={
        "title": "Protocolar réplica", "start": "2026-07-01", "amount": 2, "unit": "dias corridos",
        "owner": "mariana"})
    assert created.status_code == 201, created.text
    overdue = created.json()["due"]
    assert overdue < "2026-07-06", "o prazo de teste já está vencido"

    paragraphs, headings, footer = report(client, pid)

    assert paragraphs[0] == "Relatório da sala"
    assert headings == HEADINGS
    assert record["title"] in paragraphs[1]
    assert any("Lado do cliente: Polo ativo." in line for line in paragraphs)
    for party in record["parties"]:
        assert any(line.startswith(f"{party['side']}:") and party["name"] in line for line in paragraphs), party["name"]
    assert f"{br(overdue)} (vencido): Protocolar réplica. Responsável: Mariana Costa." in paragraphs
    count = {p["code"]: p["count"] for p in client.get(f"/api/processes/{pid}").json()["pendencias"]}
    assert count["prazo_vencido"] >= 1
    assert f"Prazos vencidos: {count['prazo_vencido']}." in paragraphs
    assert "Dados sintéticos." in footer, "a sala da demonstração é sintética"


def test_sala_sem_prazo_nem_pendencia_mostra_nada_pendente(client, monkeypatch):
    created = client.post("/api/processes/rooms", json={"title": "Sala sem prazos"})
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    monkeypatch.setattr(cases, "pendencias", lambda s, record: [])

    paragraphs, headings, footer = report(client, pid)

    assert headings == HEADINGS
    assert paragraphs[paragraphs.index("Prazos abertos") + 1] == NOTHING
    assert paragraphs[paragraphs.index("Pendências") + 1] == NOTHING
    assert "Dados sintéticos." not in footer, "sala criada à mão não é sintética"


def test_404_para_quem_nao_tem_acesso_e_sala_inexistente(client):
    pid, _, _ = scenario(client)
    felipe = {"Authorization": "Bearer " + auth.issue("felipe")}
    assert client.get(f"/api/processes/{pid}/relatorio.docx", headers=felipe).status_code == 404
    assert client.get("/api/processes/PROC-inexistente/relatorio.docx").status_code == 404
