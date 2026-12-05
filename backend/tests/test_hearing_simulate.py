"""Simulador de audiência, fase 2: os três agentes em rodadas fixas (`hearing.simulate`). Sem rota, sem rede e sem gravação.

`generation.chat` é trocado por um modelo simulado, que responde por passo e cita a primeira fonte do pacote recebido.
A sala é a de exemplo completa (dados sintéticos); as teses são cadastradas à mão.
"""
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, generation, hearing, llm
from backend.app.main import create_app
from backend.app.processes import mask_names, meta
from backend.app.store import ROOT, Store

INCIDENT = "A ré comunicou o incidente com atraso."
FINE = "A cláusula de multa é abusiva."
INTEREST = "Os juros de mora incidem desde o evento."
ANSWER = "A multa não é abusiva, pactuada entre empresas."
PURPOSE = {"abertura": "simulador · juiz", "ataque": "simulador · parte contrária", "defesa": "simulador · cliente",
           "perguntas": "simulador · juiz", "encerramento": "simulador · juiz"}
STEP = {hearing.JUDGE_OPEN: "abertura", hearing.ADVERSARY: "ataque", hearing.ADVOCATE: "defesa",
        hearing.JUDGE_ASK: "perguntas", hearing.JUDGE_CLOSE: "encerramento"}
UNAVAILABLE = {"status": "indisponivel"}


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'simulate.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def sample(client):
    """Sala de exemplo completa: inicial, contestação, réplica e decisão saneadora (dados sintéticos)."""
    room = client.post("/api/processes/sample?completo=true").json()
    return room["id"], {d["piece"]: d["id"] for d in room["case_documents"]}


def first_section(client, doc_id):
    with client.engine.begin() as conn:
        return next(iter(Store(conn).get("documents", doc_id)["sections"]))


def add_thesis(client, pid, doc_id, side, kind, text, **extra):
    response = client.post(f"/api/processes/{pid}/arguments", json={
        "document": doc_id, "section": first_section(client, doc_id), "side": side, "kind": kind,
        "text": text, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def rule(client, arg_id, doc_id, result):
    response = client.patch(f"/api/arguments/{arg_id}",
                            json={"ruled": {"document": doc_id, "section": None, "result": result}})
    assert response.status_code == 200, response.text


def scenario(client):
    """Sala completa, cliente no Polo ativo. Teses confirmadas: incidente, multa e juros do cliente, e a resposta da
    contestação (parte contrária, rebatendo o incidente)."""
    pid, docs = sample(client)
    response = client.patch(f"/api/processes/{pid}", json={"client_side": "Polo ativo"})
    assert response.status_code == 200, response.text
    incident = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", INCIDENT)
    fine = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "direito", FINE)
    interest = add_thesis(client, pid, docs["réplica"], "Polo ativo", "fato", INTEREST)
    answer = add_thesis(client, pid, docs["contestação"], "Polo passivo", "direito", ANSWER,
                        rebuts=[incident["id"]])
    rule(client, fine["id"], docs["decisão interlocutória"], "rejeitada")
    rule(client, interest["id"], docs["decisão interlocutória"], "prejudicada")
    return pid, {"incident": incident["id"], "fine": fine["id"], "interest": interest["id"],
                 "answer": answer["id"]}


def default(step, payload, first):
    """Resposta válida de cada passo, citando `first` (primeira fonte do pacote)."""
    if step == "abertura":
        return {"roteiro": [{"tema": "Incidente", "pontos": ["atraso na comunicação"],
                             "teses": [t["id"] for t in payload["dossie"]["theses"]], "fontes": [first]}]}
    if step == "ataque":
        return {"contra_argumentos": [{"texto": "A comunicação foi tardia.", "fontes": [first]}]}
    if step == "defesa":
        return {"respostas": [{"contra": "A comunicação foi tardia.", "texto": "O prazo foi observado.",
                               "fontes": [first]}],
                "lacunas": [{"texto": "Falta prova do envio."}]}
    if step == "perguntas":
        return {"perguntas": [{"para": "Polo ativo", "texto": "Qual a prova do envio?", "motivo": "Fato sem prova.",
                               "fontes": [first]}]}
    return {"pontos_fracos": {t["id"]: [{"texto": "Sem prova do incidente.", "fontes": [first]}]
                              for t in payload["teses"]},
            "temas_sem_prova": [{"texto": "Envio do incidente.", "fontes": [first]}]}


class Model:
    """`generation.chat` simulado. Recebe as mesmas mensagens e devolve o JSON do passo. `fail(passo, payload)` True
    simula chamada sem resposta. `reply[passo]` troca a resposta: dict, texto ou função de (payload, primeira fonte).
    Cada chamada fica em `calls`, com o que o código enviou."""

    def __init__(self, fail=None, reply=None):
        self.calls = []
        self.fail = fail or (lambda step, payload: False)
        self.reply = reply or {}

    def __call__(self, messages, *, max_tokens=900, timeout=45, purpose="", names=(), documents=(), log=None,
                 only=None):
        step = STEP[messages[0]["content"]]
        payload = json.loads(messages[1]["content"])
        self.calls.append({"step": step, "purpose": purpose, "names": list(names), "only": only, "payload": payload})
        if log is not None:
            log.append({"purpose": purpose})
        if self.fail(step, payload):
            return None
        first = next(iter(payload["fontes"]), "DOC-000")
        if step in self.reply:
            answer = self.reply[step](payload, first) if callable(self.reply[step]) else self.reply[step]
        else:
            answer = default(step, payload, first)
        return answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)


def run(client, monkeypatch, pid, ids, model, only=None):
    monkeypatch.setattr(generation, "chat", model)
    log = []
    with client.engine.begin() as conn:
        s = Store(conn)
        record = s.get("processes", pid)
        result = hearing.simulate(s, record, hearing.dossier(s, record, ids), log=log, only=only)
    return result, log


def expected_steps(n):
    return ["abertura", *[step for _ in range(n) for step in ("ataque", "defesa", "perguntas")], "encerramento"]


@pytest.mark.parametrize("chosen", [("incident",), ("incident", "fine")])
def test_chamadas_seguem_2_mais_3n_com_purposes_da_spec(client, monkeypatch, chosen):
    pid, ids = scenario(client)
    model = Model()
    result, log = run(client, monkeypatch, pid, [ids[k] for k in chosen], model, only={"local"})
    n = len(chosen)
    assert len(model.calls) == 2 + 3 * n
    assert [c["step"] for c in model.calls] == expected_steps(n)
    assert all(c["purpose"] == PURPOSE[c["step"]] for c in model.calls)
    assert {c["purpose"] for c in model.calls} == {
        "simulador · juiz", "simulador · parte contrária", "simulador · cliente"}
    assert all(c["only"] == {"local"} for c in model.calls)
    assert len(log) == len(model.calls)
    assert result["status"] == "generated"


def test_cada_chamada_recebe_os_nomes_da_sala(client, monkeypatch):
    pid, ids = scenario(client)
    # Pessoa física sintética: a sala de exemplo só tem empresas, e o teste precisa de um nome para mascarar.
    response = client.put(f"/api/processes/{pid}/parties", json={"parties": [
        {"name": "Maria Sintética da Silva", "side": "Polo ativo", "role": "autora"}]})
    assert response.status_code == 200, response.text
    model = Model()
    run(client, monkeypatch, pid, [ids["incident"], ids["fine"]], model)
    with client.engine.begin() as conn:
        names = mask_names(Store(conn).get("processes", pid))
    assert names, "a sala de exemplo precisa ter nomes de pessoas físicas para o teste fazer sentido"
    assert all(set(names) <= set(c["names"]) for c in model.calls)


def test_fonte_fora_do_pacote_sai_e_item_sem_fonte_valida_vai_para_sem_fonte(client, monkeypatch):
    pid, ids = scenario(client)

    def attack(payload, first):
        return {"contra_argumentos": [
            {"texto": "Ataque só com fonte inventada.", "fontes": ["DOC-999", "FONTE-QUE-NAO-EXISTE"]},
            {"texto": "Ataque com fonte válida.", "fontes": ["DOC-999", first]},
            {"texto": "Ataque sem campo de fontes."}]}

    model = Model(reply={"ataque": attack})
    result, _ = run(client, monkeypatch, pid, [ids["incident"]], model)
    first = next(iter(model.calls[1]["payload"]["fontes"]))
    block = result["por_tese"][ids["incident"]]
    assert block["contra_argumentos"] == [{"texto": "Ataque com fonte válida.", "fontes": [first]}]
    assert block["sem_fonte"] == [
        {"texto": "Ataque só com fonte inventada.", "fontes": [], "passo": "contra_argumentos"},
        {"texto": "Ataque sem campo de fontes.", "fontes": [], "passo": "contra_argumentos"}]


def test_pergunta_e_tema_sem_fonte_valida_vao_para_sem_fonte(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model(reply={
        "abertura": {"roteiro": [{"tema": "Tema sem fonte.", "fontes": []}]},
        "perguntas": lambda payload, first: {"perguntas": [
            {"para": "Polo passivo", "texto": "Pergunta sem fonte.", "motivo": "Hipótese.", "fontes": ["LEX-999"]},
            {"para": "Juízo", "texto": "Para quem?", "fontes": [first]}]}})
    result, _ = run(client, monkeypatch, pid, [ids["incident"]], model)
    block = result["por_tese"][ids["incident"]]
    assert block["perguntas"] == []
    assert block["sem_fonte"] == [{"para": "Polo passivo", "texto": "Pergunta sem fonte.", "motivo": "Hipótese.",
                                   "fontes": [], "passo": "perguntas"}]
    assert result["roteiro"] == []
    assert result["sem_fonte"] == [{"tema": "Tema sem fonte.", "fontes": [], "passo": "roteiro"}]


def test_chamada_sem_resposta_deixa_so_o_passo_indisponivel(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model(fail=lambda step, payload: step == "defesa" and payload["tese"]["id"] == ids["incident"])
    result, _ = run(client, monkeypatch, pid, [ids["incident"], ids["fine"]], model)
    broken, fine = result["por_tese"][ids["incident"]], result["por_tese"][ids["fine"]]
    assert broken["respostas"] == UNAVAILABLE and broken["lacunas"] == UNAVAILABLE
    assert broken["contra_argumentos"] and broken["perguntas"]
    assert fine["respostas"] and fine["lacunas"]
    assert isinstance(result["roteiro"], list) and isinstance(result["temas_sem_prova"], list)
    assert result["status"] == "generated"


def test_todas_as_chamadas_falhando_dao_status_unavailable(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model(fail=lambda step, payload: True)
    result, _ = run(client, monkeypatch, pid, [ids["incident"], ids["fine"]], model)
    assert len(model.calls) == 2 + 3 * 2
    assert result["status"] == "unavailable"
    assert result["roteiro"] == UNAVAILABLE and result["temas_sem_prova"] == UNAVAILABLE
    for block in result["por_tese"].values():
        for key in ("contra_argumentos", "respostas", "lacunas", "perguntas", "pontos_fracos"):
            assert block[key] == UNAVAILABLE, key


def test_resposta_fora_do_formato_vira_indisponivel(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model(reply={"ataque": "Não consegui analisar a peça.", "abertura": {"roteiro_errado": []}})
    result, _ = run(client, monkeypatch, pid, [ids["incident"]], model)
    assert result["roteiro"] == UNAVAILABLE
    assert result["por_tese"][ids["incident"]]["contra_argumentos"] == UNAVAILABLE
    assert result["por_tese"][ids["incident"]]["respostas"]
    assert result["status"] == "generated"


def test_campos_fora_do_esquema_saem_e_o_juiz_nao_preve_resultado(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model(reply={
        "abertura": lambda payload, first: {"roteiro": [{"tema": "Incidente", "fontes": [first],
                                                         "vencedor": "Polo ativo"}]},
        "perguntas": lambda payload, first: {"perguntas": [{"para": "Polo passivo", "texto": "Qual a prova?",
                                                            "fontes": [first], "resultado": "procedente",
                                                            "probabilidade": "alta"}]}})
    result, _ = run(client, monkeypatch, pid, [ids["incident"]], model)
    assert set(result["roteiro"][0]) == {"tema", "fontes", "pontos", "teses"}
    perguntas = result["por_tese"][ids["incident"]]["perguntas"]
    assert [set(p) for p in perguntas] == [{"para", "texto", "fontes"}]
    dumped = json.dumps(result, ensure_ascii=False)
    assert "vencedor" not in dumped and "procedente" not in dumped and "probabilidade" not in dumped


def test_pontos_fracos_do_encerramento_ficam_em_cada_tese(client, monkeypatch):
    pid, ids = scenario(client)
    model = Model()
    result, _ = run(client, monkeypatch, pid, [ids["incident"], ids["fine"]], model)
    first = next(iter(model.calls[-1]["payload"]["fontes"]))
    for tid in (ids["incident"], ids["fine"]):
        assert result["por_tese"][tid]["pontos_fracos"] == [{"texto": "Sem prova do incidente.", "fontes": [first]}]
    assert result["temas_sem_prova"] == [{"texto": "Envio do incidente.", "fontes": [first]}]


# ---------------------------------------------------------------- rotas de simulação (T019)

PERSON = "Maria Sintética da Silva"


def submit(client, pid, ids):
    return client.post(f"/api/processes/{pid}/hearing/simulations", json={"theses": ids})


def wait_job(client, job):
    for _ in range(400):
        current = client.get(f"/api/jobs/{job['id']}").json()
        if current["status"] != "em andamento":
            break
        time.sleep(0.02)
    assert current["status"] == "concluída", current
    return current["result"]


def stored(client, table):
    with client.engine.begin() as conn:
        return Store(conn).all(table)


def piece_id(client, pid, piece):
    with client.engine.begin() as conn:
        s = Store(conn)
        record = s.get("processes", pid)
        docs = (s.get("documents", i) for i in record["documents"])
        return next(d["id"] for d in docs if meta(d).get("piece") == piece)


def test_sem_provedor_aprovado_responde_503_e_nao_grava(client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "")
    monkeypatch.setattr(generation, "chat", lambda *a, **k: pytest.fail("a rota não pode chamar o modelo"))
    pid, ids = scenario(client)
    before = (len(stored(client, "hearing_simulations")), len(stored(client, "transmissions")))
    response = submit(client, pid, [ids["incident"]])
    assert response.status_code == 503, response.text
    assert (len(stored(client, "hearing_simulations")), len(stored(client, "transmissions"))) == before


def test_sala_em_segredo_chama_o_modelo_so_com_only_local(client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "local")
    monkeypatch.setenv("LEXGRAPH_LOCAL_LLM_URL", "http://127.0.0.1:9/v1/chat/completions")
    pid, ids = scenario(client)
    assert client.patch(f"/api/processes/{pid}", json={"secret": True}).status_code == 200
    model = Model()
    monkeypatch.setattr(generation, "chat", model)
    response = submit(client, pid, [ids["incident"]])
    assert response.status_code == 202, response.text
    wait_job(client, response.json())
    assert len(model.calls) == 2 + 3 * 1
    assert all(c["only"] == {"local"} for c in model.calls)


def test_envio_sem_nomes_de_pessoas_e_telemetria_em_transmissions(client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    pid, _ = scenario(client)
    response = client.put(f"/api/processes/{pid}/parties", json={"parties": [
        {"name": PERSON, "side": "Polo ativo", "role": "autora"}]})
    assert response.status_code == 200, response.text
    named = add_thesis(client, pid, piece_id(client, pid, "petição inicial"), "Polo ativo", "fato",
                       f"{PERSON} comunicou o incidente com atraso.")
    sent = []

    def respond(url, **kwargs):
        messages = kwargs["json"]["messages"]
        step = STEP[messages[0]["content"]]
        payload = json.loads(messages[1]["content"])
        sent.append(kwargs["json"])
        answer = default(step, payload, next(iter(payload["fontes"]), "DOC-000"))
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "model": "text", "usage": {"prompt_tokens": 40, "completion_tokens": 9},
            "choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}]})

    monkeypatch.setattr(llm.httpx, "post", respond)
    response = submit(client, pid, [named["id"]])
    assert response.status_code == 202, response.text
    wait_job(client, response.json())
    dumped = json.dumps(sent, ensure_ascii=False)
    assert len(sent) == 2 + 3 * 1
    assert PERSON not in dumped and "Maria Sintética" not in dumped and "[PARTE]" in dumped
    transmissions = client.get("/api/governance/transmissions").json()
    simulated = [t for t in transmissions if t["purpose"].startswith("simulador")]
    assert len(simulated) == 2 + 3 * 1
    assert all(t["provider"] == "neuralake" for t in simulated)


def test_mesma_entrada_reaproveita_o_job_e_as_consultas_devolvem_a_simulacao(client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    pid, ids = scenario(client)
    model = Model()
    monkeypatch.setattr(generation, "chat", model)
    first = submit(client, pid, [ids["incident"]])
    assert first.status_code == 202, first.text
    result = wait_job(client, first.json())
    again = submit(client, pid, [ids["incident"]])
    assert again.status_code == 202 and again.json()["id"] == first.json()["id"]
    wait_job(client, again.json())
    assert len(model.calls) == 2 + 3 * 1

    listed = client.get(f"/api/processes/{pid}/hearing/simulations").json()
    assert [row["id"] for row in listed] == [result["id"]]
    assert listed[0]["theses"] == [ids["incident"]] and listed[0]["result"]["status"] == "generated"
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{result['id']}").json() == listed[0]
    assert client.get(f"/api/processes/{pid}/hearing/simulations/SIM-inexistente").status_code == 404

    second = submit(client, pid, [ids["incident"], ids["fine"]])
    newer = wait_job(client, second.json())
    listed = client.get(f"/api/processes/{pid}/hearing/simulations").json()
    assert [row["id"] for row in listed] == [newer["id"], result["id"]]
    assert len(model.calls) == 2 + 3 * 1 + 2 + 3 * 2


# ---------------------------------------------------------------- desatualizada e exclusão (T027, fase 3)


def simulate_once(client, monkeypatch, pid, ids):
    """Simula as teses `ids` com o modelo simulado e devolve a simulação gravada pelo job."""
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake")
    monkeypatch.setattr(generation, "chat", Model())
    response = submit(client, pid, ids)
    assert response.status_code == 202, response.text
    return wait_job(client, response.json())


def attach_piece(client, pid):
    """Peça nova na sala: o fixture de exemplo com uma linha a mais, para não ser tomada como duplicada."""
    content = (ROOT / "data/fixtures/processo-exemplo.md").read_bytes() + b"\n\nJuntada sintetica posterior.\n"
    response = client.post(f"/api/processes/{pid}/documents", files={"file": ("juntada.md", content, "text/markdown")})
    assert response.status_code == 200, response.text


def test_outdated_falso_logo_apos_simular_e_verdadeiro_depois_de_anexar_peca(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_once(client, monkeypatch, pid, [ids["incident"]])
    assert client.get(f"/api/processes/{pid}/hearing/simulations").json()[0]["outdated"] is False
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").json()["outdated"] is False
    attach_piece(client, pid)
    assert client.get(f"/api/processes/{pid}/hearing/simulations").json()[0]["outdated"] is True
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").json()["outdated"] is True


def test_ordem_de_selecao_das_teses_nao_deixa_simulacao_desatualizada(client, monkeypatch):
    pid, ids = scenario(client)
    # Ordem inversa à dos IDs: o hash das teses não depende da ordem em que foram escolhidas.
    reverse = sorted([ids["incident"], ids["fine"]], reverse=True)
    simulate_once(client, monkeypatch, pid, reverse)
    assert client.get(f"/api/processes/{pid}/hearing/simulations").json()[0]["outdated"] is False


def test_outdated_verdadeiro_depois_de_editar_tese_escolhida(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_once(client, monkeypatch, pid, [ids["incident"]])
    # Tese que não foi escolhida: editá-la não muda a simulação.
    assert client.patch(f"/api/arguments/{ids['interest']}", json={"text": INTEREST + " Pedido reiterado."}
                        ).status_code == 200
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").json()["outdated"] is False
    response = client.patch(f"/api/arguments/{ids['incident']}",
                            json={"text": "A ré comunicou o incidente dentro do prazo."})
    assert response.status_code == 200, response.text
    assert client.get(f"/api/processes/{pid}/hearing/simulations").json()[0]["outdated"] is True
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").json()["outdated"] is True


def test_delete_403_para_quem_nao_pode_editar_a_sala(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_once(client, monkeypatch, pid, [ids["incident"]])
    assert client.put(f"/api/processes/{pid}/members", json={"members": ["felipe"]}).status_code == 200
    felipe = {"Authorization": "Bearer " + auth.issue("felipe")}
    denied = client.delete(f"/api/processes/{pid}/hearing/simulations/{sim['id']}", headers=felipe)
    assert denied.status_code == 403, denied.text
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").status_code == 200


def test_delete_404_para_simulacao_de_outra_sala_ou_inexistente(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_once(client, monkeypatch, pid, [ids["incident"]])
    other = client.post("/api/processes/rooms", json={"title": "Sala sintética de outro processo", "members": [],
                                                       "secret": False})
    assert other.status_code == 201, other.text
    wrong_room = client.delete(f"/api/processes/{other.json()['id']}/hearing/simulations/{sim['id']}")
    assert wrong_room.status_code == 404, wrong_room.text
    missing = client.delete(f"/api/processes/{pid}/hearing/simulations/SIM-inexistente")
    assert missing.status_code == 404, missing.text
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").status_code == 200


def test_delete_pelo_criador_remove_e_get_por_id_responde_404(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_once(client, monkeypatch, pid, [ids["incident"]])
    response = client.delete(f"/api/processes/{pid}/hearing/simulations/{sim['id']}")
    assert response.status_code == 200, response.text
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").status_code == 404
    assert client.get(f"/api/processes/{pid}/hearing/simulations").json() == []


def test_perfil_com_process_write_apaga_simulacao_de_outro_autor(client, monkeypatch):
    pid, ids = scenario(client)
    sim = simulate_once(client, monkeypatch, pid, [ids["incident"]])
    ricardo = {"Authorization": "Bearer " + auth.issue("ricardo")}
    response = client.delete(f"/api/processes/{pid}/hearing/simulations/{sim['id']}", headers=ricardo)
    assert response.status_code == 200, response.text
    assert client.get(f"/api/processes/{pid}/hearing/simulations/{sim['id']}").status_code == 404
