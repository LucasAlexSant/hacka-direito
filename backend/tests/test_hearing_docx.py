"""Roteiro da audiência em DOCX (simulador, fase 4, T033): lê a simulação gravada pelo job, sem IA e sem rede.

A simulação é criada como em test_hearing_simulate.py, com `generation.chat` trocado pelo modelo simulado. Sala de
exemplo completa, com dados sintéticos.
"""
import io

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, generation, llm
from backend.app.main import create_app
from backend.app.store import Store
from backend.tests.test_hearing_simulate import Model, scenario, wait_job

NO_SOURCE = "Hipótese do modelo, sem fonte nas peças."


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'docx.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def simulate(client, monkeypatch, pid, ids, model=None):
    """Simula as teses `ids` pelo job, com o modelo simulado. Devolve a simulação gravada."""
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    monkeypatch.setattr(generation, "chat", model or Model())
    response = client.post(f"/api/processes/{pid}/hearing/simulations", json={"theses": ids})
    assert response.status_code == 202, response.text
    return wait_job(client, response.json())


def roteiro(client, pid, sim, headers=None):
    return client.get(f"/api/processes/{pid}/hearing/simulations/{sim}/roteiro.docx", headers=headers)


def read(response):
    """Texto dos parágrafos e do rodapé do DOCX devolvido. Confere que a resposta é 200."""
    assert response.status_code == 200, response.text
    document = Document(io.BytesIO(response.content))
    body = "\n".join(p.text for p in document.paragraphs)
    footer = "\n".join(p.text for p in document.sections[0].footer.paragraphs)
    return body, footer


def test_roteiro_tem_os_blocos_da_tela_e_o_titulo_da_peca_citada(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    fonte = sim["result"]["por_tese"][ids["incident"]]["contra_argumentos"][0]["fontes"][0]
    with client.engine.begin() as conn:
        title = Store(conn).get("documents", fonte)["title"]
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: pytest.fail("o roteiro não pode chamar a rede"))
    body, footer = read(roteiro(client, pid, sim["id"]))
    for heading in ("Roteiro de audiência", "Roteiro", "Perguntas do juiz", "Pontos fracos e lacunas",
                    "Contra-argumentos"):
        assert heading in body, heading
    assert title in body
    assert "treino" in footer
    assert "Dados sintéticos." in footer, "a sala da demonstração é sintética"


def test_404_para_simulacao_de_outra_sala_e_para_quem_nao_tem_acesso(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    other = client.post("/api/processes/rooms", json={"title": "Sala sintética de outro processo", "members": [],
                                                       "secret": False})
    assert other.status_code == 201, other.text
    assert roteiro(client, other.json()["id"], sim["id"]).status_code == 404
    felipe = {"Authorization": "Bearer " + auth.issue("felipe")}
    assert roteiro(client, pid, sim["id"], headers=felipe).status_code == 404
    assert roteiro(client, pid, "SIM-inexistente").status_code == 404


def test_409_para_simulacao_sem_resposta_do_modelo(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]], Model(fail=lambda step, payload: True))
    assert sim["result"]["status"] == "unavailable"
    response = roteiro(client, pid, sim["id"])
    assert response.status_code == 409, response.text


def test_passo_indisponivel_aparece_como_etapa_indisponivel(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model(fail=lambda step, payload: step == "abertura")
    sim = simulate(client, monkeypatch, pid, [ids["incident"]], model)
    assert sim["result"]["status"] == "generated"
    body, _ = read(roteiro(client, pid, sim["id"]))
    assert "Etapa indisponível." in body


def test_hipoteses_sem_fonte_vao_por_ultimo_com_o_aviso(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model(reply={"ataque": {"contra_argumentos": [{"texto": "Ataque sem fonte válida.",
                                                           "fontes": ["DOC-999"]}]}})
    sim = simulate(client, monkeypatch, pid, [ids["incident"]], model)
    body, _ = read(roteiro(client, pid, sim["id"]))
    assert "Ataque sem fonte válida." in body
    assert body.index(NO_SOURCE) > body.index("Contra-argumentos")
    assert body.rindex("Hipóteses sem fonte") > body.index("Contra-argumentos")
