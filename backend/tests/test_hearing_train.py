"""Modo treino da simulação (fase 4): `hearing.train` e `POST .../hearing/simulations/{sim}/treino`.

A sala, as teses e a simulação vêm de test_hearing_simulate.py, com `generation.chat` trocado pelo modelo simulado.
O juiz do treino é simulado aqui (`Judge`). Dados sintéticos; nenhum teste faz chamada de rede.
"""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, generation, hearing
from backend.app.main import create_app
from backend.app.processes import mask_names
from backend.app.store import Store
from backend.tests.test_hearing_simulate import Model, scenario, stored, submit, wait_job

PERSON = "Maria Sintética da Silva"
ANSWER = "A comunicação foi feita no prazo, conforme o e-mail juntado aos autos."


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'train.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def gaps(payload, first):
    return {"lacunas": [{"texto": "Falta prova do envio.", "fontes": [first]}]}


class Judge:
    """`generation.chat` simulado para o treino. `answer(payload, primeira fonte)` devolve o objeto JSON, ou None para
    chamada sem resposta. Cada chamada fica em `calls`, com os nomes recebidos; a telemetria vai para `log`."""

    def __init__(self, answer=gaps):
        self.calls = []
        self.answer = answer

    def __call__(self, messages, *, max_tokens=900, timeout=45, purpose="", names=(), documents=(), log=None,
                 only=None):
        payload = json.loads(messages[1]["content"])
        self.calls.append({"purpose": purpose, "names": list(names), "only": only, "payload": payload})
        if log is not None:
            log.append({"purpose": purpose, "documents": list(documents),
                        "attempts": [{"provider": "neuralake", "status": "ok"}], "sha256": "0" * 64, "bytes": 10,
                        "masked": 0, "prompt_version": hearing.PROMPT_VERSION})
        answer = self.answer(payload, next(iter(payload["fontes"]), "DOC-000"))
        return None if answer is None else json.dumps(answer, ensure_ascii=False)


def provider(monkeypatch, approved="neuralake"):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_LOCAL_LLM_URL", "http://127.0.0.1:9/v1/chat/completions")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", approved)


def simulate(client, monkeypatch, pid, ids, model=None, approved="neuralake"):
    """Simula as teses `ids` pelo job, com o modelo simulado. Devolve a simulação gravada (resultado do job)."""
    provider(monkeypatch, approved)
    monkeypatch.setattr(generation, "chat", model or Model())
    response = submit(client, pid, ids)
    assert response.status_code == 202, response.text
    return wait_job(client, response.json())


def treino(client, pid, sim, tese, pergunta=0, resposta=ANSWER):
    return client.post(f"/api/processes/{pid}/hearing/simulations/{sim}/treino",
                       json={"tese": tese, "pergunta": pergunta, "resposta": resposta})


def transmissions(client):
    return len(stored(client, "transmissions"))


def add_person(client, pid):
    response = client.put(f"/api/processes/{pid}/parties", json={"parties": [
        {"name": PERSON, "side": "Polo ativo", "role": "autora"}]})
    assert response.status_code == 200, response.text


def test_treino_faz_uma_chamada_com_os_nomes_da_sala(client, monkeypatch):
    pid, ids = scenario(client)
    add_person(client, pid)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    before = transmissions(client)
    response = treino(client, pid, sim["id"], ids["incident"])
    assert response.status_code == 202, response.text
    assert response.json()["kind"] == "treino"
    result = wait_job(client, response.json())
    assert len(judge.calls) == 1
    call = judge.calls[0]
    assert call["purpose"] == "simulador · juiz"
    assert call["only"] is None
    with client.engine.begin() as conn:
        names = mask_names(Store(conn).get("processes", pid))
    assert names and set(names) <= set(call["names"])
    assert call["payload"]["resposta"] == ANSWER
    assert call["payload"]["pergunta"]["texto"] == sim["result"]["por_tese"][ids["incident"]]["perguntas"][0]["texto"]
    assert result["status"] == "generated"
    # A telemetria da chamada vai para a governança: uma linha em transmissions, do próprio treino.
    assert [t["purpose"] for t in stored(client, "transmissions")] == ["simulador · juiz"]
    assert before == 0


def test_lacuna_sem_fonte_valida_vai_para_sem_fonte(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])

    def answer(payload, first):
        return {"lacunas": [{"texto": "Lacuna com fonte inventada.", "fontes": ["DOC-999", "LEX-999"]},
                            {"texto": "Falta prova do envio.", "fontes": ["DOC-999", first]},
                            {"texto": "Lacuna sem campo de fontes."}]}

    judge = Judge(answer)
    monkeypatch.setattr(generation, "chat", judge)
    response = treino(client, pid, sim["id"], ids["incident"])
    assert response.status_code == 202, response.text
    result = wait_job(client, response.json())
    first = next(iter(judge.calls[0]["payload"]["fontes"]))
    assert result["lacunas"] == [{"texto": "Falta prova do envio.", "fontes": [first]}]
    assert result["sem_fonte"] == [
        {"texto": "Lacuna com fonte inventada.", "fontes": [], "passo": "lacunas"},
        {"texto": "Lacuna sem campo de fontes.", "fontes": [], "passo": "lacunas"}]


def test_no_maximo_quatro_lacunas(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])

    def answer(payload, first):
        return {"lacunas": [{"texto": f"Lacuna {n}.", "fontes": [first]} for n in range(1, 7)]}

    monkeypatch.setattr(generation, "chat", Judge(answer))
    result = wait_job(client, treino(client, pid, sim["id"], ids["incident"]).json())
    assert [item["texto"] for item in result["lacunas"]] == ["Lacuna 1.", "Lacuna 2.", "Lacuna 3.", "Lacuna 4."]


@pytest.mark.parametrize("answer", [lambda payload, first: None,
                                    lambda payload, first: "Não consegui avaliar a resposta."])
def test_chamada_sem_resposta_ou_fora_do_formato_dá_unavailable(client, monkeypatch, answer):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    judge = Judge(answer)
    monkeypatch.setattr(generation, "chat", judge)
    response = treino(client, pid, sim["id"], ids["incident"])
    assert response.status_code == 202, response.text
    result = wait_job(client, response.json())
    assert len(judge.calls) == 1
    assert result == {"status": "unavailable", "lacunas": [], "sem_fonte": []}


def test_resposta_do_advogado_nao_e_gravada_em_tabela(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    monkeypatch.setattr(generation, "chat", Judge())
    wait_job(client, treino(client, pid, sim["id"], ids["incident"]).json())
    tables = {name: stored(client, name) for name in ("jobs", "hearing_simulations", "transmissions", "audit_events")}
    assert ANSWER not in json.dumps(tables, ensure_ascii=False)


def test_mesma_resposta_reaproveita_o_job(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    first = treino(client, pid, sim["id"], ids["incident"])
    wait_job(client, first.json())
    again = treino(client, pid, sim["id"], ids["incident"])
    assert again.status_code == 202 and again.json()["id"] == first.json()["id"]
    assert len(judge.calls) == 1


def test_sala_em_segredo_usa_so_o_modelo_local(client, monkeypatch):
    pid, ids = scenario(client)
    assert client.patch(f"/api/processes/{pid}", json={"secret": True}).status_code == 200
    sim = simulate(client, monkeypatch, pid, [ids["incident"]], approved="local")
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    response = treino(client, pid, sim["id"], ids["incident"])
    assert response.status_code == 202, response.text
    wait_job(client, response.json())
    assert len(judge.calls) == 1
    assert judge.calls[0]["only"] == {"local"}


# ---------------------------------------------------------------- recusas antes do job


def test_404_simulacao_de_outra_sala(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    other = client.post("/api/processes/rooms", json={"title": "Sala sintética de outro processo", "members": [],
                                                       "secret": False})
    assert other.status_code == 201, other.text
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    before = transmissions(client)
    response = treino(client, other.json()["id"], sim["id"], ids["incident"])
    assert response.status_code == 404, response.text
    assert judge.calls == [] and transmissions(client) == before


def test_404_simulacao_inexistente(client, monkeypatch):
    pid, ids = scenario(client)
    simulate(client, monkeypatch, pid, [ids["incident"]])
    response = treino(client, pid, "SIM-inexistente", ids["incident"])
    assert response.status_code == 404, response.text


def test_409_simulacao_unavailable(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]], model=Model(fail=lambda step, payload: True))
    assert sim["result"]["status"] == "unavailable"
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    before = transmissions(client)
    response = treino(client, pid, sim["id"], ids["incident"])
    assert response.status_code == 409, response.text
    assert judge.calls == [] and transmissions(client) == before


def test_409_perguntas_da_tese_indisponiveis(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]],
                   model=Model(fail=lambda step, payload: step == "perguntas"))
    assert sim["result"]["por_tese"][ids["incident"]]["perguntas"] == {"status": "indisponivel"}
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    response = treino(client, pid, sim["id"], ids["incident"])
    assert response.status_code == 409, response.text
    assert judge.calls == []


def test_422_tese_fora_da_simulacao_pergunta_fora_da_lista_e_resposta_vazia(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    before = transmissions(client)
    cases = [
        treino(client, pid, sim["id"], ids["fine"]),
        treino(client, pid, sim["id"], ids["incident"], pergunta=5),
        treino(client, pid, sim["id"], ids["incident"], resposta="   "),
        treino(client, pid, sim["id"], ids["incident"], resposta="x" * 1501),
    ]
    assert [c.status_code for c in cases] == [422, 422, 422, 422]
    assert judge.calls == [] and transmissions(client) == before


def test_503_sem_provedor_aprovado_nao_grava_nem_chama_o_modelo(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate(client, monkeypatch, pid, [ids["incident"]])
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "")
    judge = Judge()
    monkeypatch.setattr(generation, "chat", judge)
    before = (transmissions(client), len(stored(client, "jobs")))
    response = treino(client, pid, sim["id"], ids["incident"])
    assert response.status_code == 503, response.text
    assert judge.calls == []
    assert (transmissions(client), len(stored(client, "jobs"))) == before
