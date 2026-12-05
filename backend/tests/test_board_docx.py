"""Quadro de teses em DOCX (GET /api/processes/{id}/board.docx): lê `arguments.board`, sem IA e sem rede.

Sala de exemplo completa, com dados sintéticos; as teses são cadastradas à mão, como em test_hearing.py.
"""
import io

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, llm
from backend.app import processes as cases
from backend.app.main import create_app
from backend.app.store import Store
from backend.tests.test_hearing import ANSWER, DRAFT, INCIDENT, add_thesis, sample, scenario

COLUMN_HEADINGS = ("A favor", "Contra", "Em disputa", "Sem resposta")
REASON = "Motivo: Tese de fato sem prova indicada (ônus da prova, CPC, art. 373)."


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'board_docx.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def board_docx(client, pid, headers=None):
    return client.get(f"/api/processes/{pid}/board.docx", headers=headers)


def read(response):
    """Parágrafos do DOCX devolvido e texto do rodapé. Confere que a resposta é 200 e um arquivo DOCX."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    document = Document(io.BytesIO(response.content))
    paragraphs = [p.text for p in document.paragraphs]
    footer = "\n".join(p.text for p in document.sections[0].footer.paragraphs)
    return paragraphs, footer


def has(paragraphs, text):
    """Algum parágrafo contém o texto (para as linhas com data, sala e lado do cliente)."""
    return any(text in paragraph for paragraph in paragraphs)


def test_quadro_tem_titulo_colunas_e_tese_confirmada_da_sala(client, monkeypatch):
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: pytest.fail("o quadro não pode chamar a rede"))
    pid, _, _ = scenario(client)
    with client.engine.begin() as conn:
        title = Store(conn).get("processes", pid)["title"]
    paragraphs, footer = read(board_docx(client, pid))
    assert "Quadro de teses" in paragraphs
    assert has(paragraphs, title)
    assert has(paragraphs, "Lado do cliente: Polo ativo.")
    for heading in COLUMN_HEADINGS:
        assert heading in paragraphs, heading
    assert paragraphs.index("A favor") < paragraphs.index("Contra") < paragraphs.index("Em disputa")
    assert paragraphs.index("Em disputa") < paragraphs.index("Sem resposta")
    assert INCIDENT in paragraphs
    assert paragraphs.index("Contra") < paragraphs.index(INCIDENT) < paragraphs.index("Em disputa")
    assert REASON in paragraphs, "o motivo da coluna aparece na tese"
    assert "Dados sintéticos." in footer, "a sala da demonstração é sintética"


def test_tese_nao_confirmada_fica_fora_do_quadro(client):
    pid, docs, _ = scenario(client)
    draft = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", DRAFT)
    assert client.patch(f"/api/arguments/{draft['id']}", json={"confirmed": False}).status_code == 200
    assert [t["id"] for t in client.get(f"/api/processes/{pid}/board").json()["proposals"]] == [draft["id"]]
    paragraphs, _ = read(board_docx(client, pid))
    assert not has(paragraphs, DRAFT)
    assert INCIDENT in paragraphs


def test_sem_lado_do_cliente_mostra_as_teses_por_polo(client):
    pid, docs = sample(client)
    # A sala de exemplo já vem com lado do cliente, e PATCH não o limpa (refresh o recalcula pelas partes). Por isso o
    # registro recebe o lado vazio direto, como uma sala sem cliente definido.
    with client.engine.begin() as conn:
        cases.save(Store(conn), pid, client={"side": None, "party": None})
    add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", INCIDENT)
    add_thesis(client, pid, docs["contestação"], "Polo passivo", "direito", ANSWER)
    paragraphs, _ = read(board_docx(client, pid))
    assert has(paragraphs, "Lado do cliente: não definido.")
    assert "Polo ativo" in paragraphs and "Polo passivo" in paragraphs
    for heading in COLUMN_HEADINGS:
        assert heading not in paragraphs, heading
    assert paragraphs.index("Polo ativo") < paragraphs.index(INCIDENT) < paragraphs.index("Polo passivo")
    assert ANSWER in paragraphs
    assert not has(paragraphs, "Motivo:"), "sem colunas, não há motivos"


def test_404_para_quem_nao_tem_acesso_e_sala_inexistente(client):
    pid, _, _ = scenario(client)
    felipe = {"Authorization": "Bearer " + auth.issue("felipe")}
    assert board_docx(client, pid, headers=felipe).status_code == 404
    assert board_docx(client, "PROC-inexistente").status_code == 404
