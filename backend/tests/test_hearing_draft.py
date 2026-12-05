"""Tese em rascunho (simulador, fase 4, T038): texto livre testado sem cadastro no quadro. Sem rede: `generation.chat` é
trocado pelo modelo simulado de test_hearing_simulate. A sala é a de exemplo completa (dados sintéticos).
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, generation, hearing, llm
from backend.app.main import create_app
from backend.app.store import Store
from backend.tests.test_hearing_docx import read, roteiro
from backend.tests.test_hearing_simulate import Model, scenario, simulate_once, wait_job

DRAFT = "A cláusula de multa só se aplica depois da notificação."
DRAFT_DETAIL = "Tese não cadastrada: sem citações, provas nem rebates registrados."


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'draft.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def prep(client, pid, theses, rascunho):
    return client.post(f"/api/processes/{pid}/hearing/prep", json={"theses": theses, "rascunho": rascunho})


def send(client, pid, theses, rascunho):
    return client.post(f"/api/processes/{pid}/hearing/simulations", json={"theses": theses, "rascunho": rascunho})


def stored(client, table):
    with client.engine.begin() as conn:
        return Store(conn).all(table)


def codes(report, arg_id):
    return [w["code"] for w in report["weaknesses"][arg_id]]


def dossier_of(client, pid, theses, rascunho):
    with client.engine.begin() as conn:
        s = Store(conn)
        return hearing.dossier(s, s.get("processes", pid), theses, rascunho)


def simulate_draft(client, monkeypatch, pid, theses, rascunho, model=None):
    """Simula com o rascunho pelo job, com o modelo simulado. Devolve a simulação gravada."""
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    monkeypatch.setattr(generation, "chat", model or Model())
    response = send(client, pid, theses, rascunho)
    assert response.status_code == 202, response.text
    return wait_job(client, response.json())


def test_rascunho_sozinho_responde_200_e_so_tem_o_ponto_fraco_rascunho(client):
    pid, _ = scenario(client)
    response = prep(client, pid, [], DRAFT)
    assert response.status_code == 200, response.text
    report = response.json()
    assert [t["id"] for t in report["theses"]] == ["RASCUNHO"]
    assert report["theses"][0]["text"] == DRAFT and report["theses"][0]["status"] == "rascunho"
    assert codes(report, "RASCUNHO") == ["rascunho"]
    assert report["weaknesses"]["RASCUNHO"][0]["label"] == "Tese em rascunho, sem cadastro"
    assert report["weaknesses"]["RASCUNHO"][0]["detail"] == DRAFT_DETAIL


def test_rascunho_com_tese_do_quadro_mantem_os_pontos_da_tese(client):
    pid, ids = scenario(client)
    report = prep(client, pid, [ids["incident"]], DRAFT).json()
    assert [t["id"] for t in report["theses"]] == [ids["incident"], "RASCUNHO"]
    assert codes(report, ids["incident"]) == ["sem_prova", "impugnada", "sem_rebate"]
    assert codes(report, "RASCUNHO") == ["rascunho"]


def test_rascunho_sem_espacos_nas_pontas_e_limite_de_400_caracteres(client):
    pid, _ = scenario(client)
    assert prep(client, pid, [], "a" * 400).status_code == 200
    padded = prep(client, pid, [], "   " + "a" * 400 + "  ")
    assert padded.status_code == 200, padded.text
    assert padded.json()["theses"][0]["text"] == "a" * 400


def test_rascunho_vazio_longo_ou_com_cinco_teses_do_quadro_responde_422(client):
    pid, _ = scenario(client)
    refused = {
        "vazio": prep(client, pid, [], ""),
        "so_espacos": prep(client, pid, [], "   "),
        "mais_de_400": prep(client, pid, [], "a" * 401),
        "cinco_teses_e_o_rascunho": prep(client, pid, [f"ARG-{n}" for n in range(5)], DRAFT),
    }
    for case, response in refused.items():
        assert response.status_code == 422, case


def test_envio_com_rascunho_invalido_responde_422_e_nao_cria_simulacao(client, monkeypatch):
    pid, ids = scenario(client)
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    monkeypatch.setattr(generation, "chat", lambda *a, **k: pytest.fail("a recusa não pode chamar o modelo"))
    refused = [send(client, pid, [ids["incident"]], ""), send(client, pid, [], "a" * 401),
               send(client, pid, [f"ARG-{n}" for n in range(5)], DRAFT)]
    assert [r.status_code for r in refused] == [422, 422, 422]
    assert stored(client, "hearing_simulations") == []


def test_simulacao_so_com_rascunho_e_valida_e_passa_pelos_tres_agentes(client, monkeypatch):
    pid, _ = scenario(client)
    model = Model()
    sim = simulate_draft(client, monkeypatch, pid, [], "  " + DRAFT + "  ", model)
    assert sim["result"]["status"] == "generated"
    assert len(model.calls) == 2 + 3 * 1
    assert any(c["step"] == "ataque" and c["payload"]["tese"]["id"] == "RASCUNHO" for c in model.calls)
    assert model.calls[0]["payload"]["dossie"]["theses"][-1]["text"] == DRAFT
    row = stored(client, "hearing_simulations")[0]
    assert row["rascunho"] == DRAFT and row["theses"] == []


def test_simulacao_com_rascunho_grava_o_texto_e_outdated_fica_falso_logo_depois(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model()
    sim = simulate_draft(client, monkeypatch, pid, [ids["incident"]], DRAFT, model)
    assert len(model.calls) == 2 + 3 * 2
    row = stored(client, "hearing_simulations")[0]
    assert row["id"] == sim["id"] and row["rascunho"] == DRAFT
    assert row["theses"] == [ids["incident"]], "theses guarda só os IDs do quadro"
    assert client.get(f"/api/processes/{pid}/hearing/simulations").json()[0]["outdated"] is False
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").json()["outdated"] is False


def test_nenhuma_linha_nova_em_arguments_depois_de_simular_com_rascunho(client, monkeypatch):
    pid, ids = scenario(client)
    before = len(stored(client, "arguments"))
    simulate_draft(client, monkeypatch, pid, [ids["incident"]], DRAFT)
    prep(client, pid, [ids["incident"]], DRAFT)
    arguments = stored(client, "arguments")
    assert len(arguments) == before
    assert all(DRAFT not in a["text"] for a in arguments)


def test_texto_do_rascunho_entra_no_hash_das_teses(client):
    pid, ids = scenario(client)
    first = hearing.arguments_hash(dossier_of(client, pid, [ids["incident"]], DRAFT))
    other = hearing.arguments_hash(dossier_of(client, pid, [ids["incident"]], DRAFT + " Outro texto."))
    same = hearing.arguments_hash(dossier_of(client, pid, [ids["incident"]], "  " + DRAFT + " "))
    without = hearing.arguments_hash(dossier_of(client, pid, [ids["incident"]], None))
    assert first != other and first == same and first != without


def test_simulacao_antiga_sem_o_campo_rascunho_continua_valida(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_once(client, monkeypatch, pid, [ids["incident"]])
    with client.engine.begin() as conn:
        s = Store(conn)
        row = s.get("hearing_simulations", sim["id"])
        s.put("hearing_simulations", sim["id"],
              **{k: v for k, v in row.items() if k not in ("id", "rascunho")})
    listed = client.get(f"/api/processes/{pid}/hearing/simulations").json()
    assert "rascunho" not in listed[0] and listed[0]["outdated"] is False
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").status_code == 200


def test_roteiro_com_rascunho_contem_tese_em_rascunho(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_draft(client, monkeypatch, pid, [ids["incident"]], DRAFT)
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: pytest.fail("o roteiro não pode chamar a rede"))
    body, _ = read(roteiro(client, pid, sim["id"]))
    assert f"Tese em rascunho: {DRAFT}\n" in body
    assert f"{DRAFT} (None" not in body
