"""Simulador de audiência, fase 1: dossiê e pontos fracos sem IA. Sem rota, sem rede e sem gravação.

A sala é a de exemplo completa (dados sintéticos). As teses são cadastradas à mão, para o teste não depender de
extração por IA.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, consistency, hearing
from backend.app.main import create_app
from backend.app.processes import UploadError, meta
from backend.app.store import ROOT, Store

INCIDENT = "A ré comunicou o incidente com atraso."
FINE = "A cláusula de multa é abusiva."
INTEREST = "Os juros de mora incidem desde o evento."
ANSWER = "A multa não é abusiva, pactuada entre empresas."
REPLY = "A resposta à contestação basta para afastar a multa."
DRAFT = "Tese em rascunho sem confirmação."


@pytest.fixture
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'hearing.sqlite'}")
    with TestClient(create_app(engine)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        test.engine = engine
        yield test


def sample(client):
    """Sala de exemplo completa: inicial, contestação, réplica e decisão saneadora (dados sintéticos)."""
    room = client.post("/api/processes/sample?completo=true").json()
    return room["id"], {d["piece"]: d["id"] for d in room["case_documents"]}


def set_client(client, pid):
    response = client.patch(f"/api/processes/{pid}", json={"client_side": "Polo ativo"})
    assert response.status_code == 200, response.text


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


def dossier(client, pid, ids):
    with client.engine.begin() as conn:
        s = Store(conn)
        return hearing.dossier(s, s.get("processes", pid), ids)


def refusal(client, pid, ids):
    with pytest.raises(UploadError) as error:
        dossier(client, pid, ids)
    return error.value.status, error.value.message


def codes(report, arg_id):
    return [w["code"] for w in report["weaknesses"][arg_id]]


def set_controversies(client, doc_id, items):
    """Grava os pontos controvertidos como a extração por IA gravaria (metadata.extraction.controversies)."""
    with client.engine.begin() as conn:
        s = Store(conn)
        doc = s.get("documents", doc_id)
        extraction = {**(meta(doc).get("extraction") or {}), "controversies": items}
        s.put("documents", doc_id, **{**{k: v for k, v in doc.items() if k != "id"},
                                      "metadata": {**meta(doc), "extraction": extraction}})


def scenario(client):
    """Sala completa, cliente no Polo ativo. Teses: incidente (fato sem prova, impugnado pela contestação), multa
    (direito sem citação, rejeitada), juros (fato sem prova, prejudicado) e a resposta da contestação."""
    pid, docs = sample(client)
    set_client(client, pid)
    incident = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", INCIDENT)
    fine = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "direito", FINE)
    interest = add_thesis(client, pid, docs["réplica"], "Polo ativo", "fato", INTEREST)
    answer = add_thesis(client, pid, docs["contestação"], "Polo passivo", "direito", ANSWER,
                        rebuts=[incident["id"]])
    rule(client, fine["id"], docs["decisão interlocutória"], "rejeitada")
    rule(client, interest["id"], docs["decisão interlocutória"], "prejudicada")
    return pid, docs, {"incident": incident["id"], "fine": fine["id"], "interest": interest["id"],
                       "answer": answer["id"]}


def test_dossie_lista_pecas_na_ordem_dos_autos_sem_lacunas(client):
    pid, _, ids = scenario(client)
    report = dossier(client, pid, [ids["incident"]])
    assert report["client"] == "Polo ativo" and report["adversary"] == "Polo passivo"
    assert [p["piece"] for p in report["pieces"]] == [
        "petição inicial", "contestação", "réplica", "decisão interlocutória"]
    assert [p["ordem"] for p in report["pieces"]] == [1, 2, 3, 4]
    assert report["missing"] == []


def test_lacuna_aparece_quando_a_replica_sai_da_sala(client):
    pid, docs = sample(client)
    set_client(client, pid)
    incident = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", INCIDENT)
    response = client.delete(f"/api/processes/{pid}/documents/{docs['réplica']}")
    assert response.status_code == 200, response.text
    assert dossier(client, pid, [incident["id"]])["missing"] == ["réplica"]


def test_controversias_das_pecas_de_juizo_sem_repeticao(client):
    pid, docs = sample(client)
    set_client(client, pid)
    incident = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", INCIDENT)
    judge = docs["decisão interlocutória"]
    set_controversies(client, judge, ["prazo de comunicação do incidente",
                                      "Prazo de comunicação do incidente",
                                      "juros de mora desde o evento"])
    set_controversies(client, docs["contestação"], ["tema que só a contestação levanta"])
    report = dossier(client, pid, [incident["id"]])
    assert report["controversies"] == [
        {"texto": "prazo de comunicação do incidente", "document": judge},
        {"texto": "juros de mora desde o evento", "document": judge}]


def test_impugnada_rejeitada_prejudicada_e_sem_rebate_no_dossie(client):
    pid, _, ids = scenario(client)
    report = dossier(client, pid, [ids["incident"], ids["fine"], ids["interest"]])
    assert [t["id"] for t in report["theses"]] == [ids["incident"], ids["fine"], ids["interest"]]
    assert [t["id"] for t in report["opposing"]] == [ids["answer"]]
    assert codes(report, ids["incident"]) == ["sem_prova", "impugnada", "sem_rebate"]
    assert codes(report, ids["fine"]) == ["sem_fundamento", "rejeitada"]
    assert codes(report, ids["interest"]) == ["sem_prova", "prejudicada"]
    assert report["weaknesses"][ids["incident"]][0]["label"] == "Fato sem prova apontada"


def test_resposta_do_cliente_a_contraparte_evita_sem_rebate(client):
    pid, docs, ids = scenario(client)
    add_thesis(client, pid, docs["réplica"], "Polo ativo", "direito", REPLY, rebuts=[ids["answer"]])
    report = dossier(client, pid, [ids["incident"]])
    assert codes(report, ids["incident"]) == ["sem_prova", "impugnada"]


def test_recusas_da_escolha_de_teses_devolvem_422(client):
    pid, docs, ids = scenario(client)
    draft = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", DRAFT)
    assert client.patch(f"/api/arguments/{draft['id']}", json={"confirmed": False}).status_code == 200
    assert refusal(client, pid, []) == (422, "Escolha ao menos uma tese para simular.")
    assert refusal(client, pid, ["ARG-inexistente"])[0] == 422
    assert refusal(client, pid, [ids["answer"]]) == (
        422, f"Tese de outro polo: {ids['answer']}. Escolha teses do polo do cliente.")
    assert refusal(client, pid, [draft["id"]])[0] == 422
    assert refusal(client, pid, [f"ARG-{n}" for n in range(6)]) == (
        422, "Escolha no máximo 5 teses para simular.")


def test_sem_pecas_ou_sem_lado_do_cliente_devolve_409(client):
    empty = client.post("/api/processes/rooms", json={"title": "Vazia"}).json()
    assert refusal(client, empty["id"], []) == (409, hearing.NO_PIECES)
    text = (ROOT / "data/fixtures/processo-exemplo-inicial.md").read_bytes()
    room = client.post("/api/processes/rooms", json={"title": "Sem lado"}).json()
    added = client.post(f"/api/processes/{room['id']}/documents",
                        files={"file": ("inicial.md", text, "text/markdown")},
                        data={"piece": "petição inicial", "side": "Polo ativo"}).json()
    assert added["added"]
    assert refusal(client, room["id"], []) == (409, hearing.NO_CLIENT)


def test_norma_revogada_ou_nao_localizada_aponta_dispositivo_com_problema():
    revoked = thesis(kind="direito", citations=["CDC, art. 13"], law=[
        {"norma": "CDC", "artigo": "Art. 13", "status": consistency.ARTICLE_STATES["revogado"]}])
    missing = thesis(kind="direito", citations=["CDC, art. 99"], law=[
        {"norma": "CDC", "artigo": "Art. 99", "status": consistency.ARTICLE_STATES["não localizado"]}])
    not_checked = thesis(kind="direito", citations=["CDC, art. 1"], law=[
        {"norma": "CDC", "artigo": "Art. 1", "status": "não conferido no acervo"}])
    assert [w["code"] for w in hearing.weaknesses(revoked, [])] == ["norma_problema"]
    assert hearing.weaknesses(missing, [])[0]["label"] == "Dispositivo com problema no acervo"
    assert hearing.weaknesses(not_checked, []) == []


def test_codigos_seguem_a_ordem_da_tabela_e_resposta_do_cliente_os_evita():
    arg = thesis(id="ARG-a", status="impugnada", ruled={"document": "DOC-1", "section": None, "result": "rejeitada"})
    rebutter = thesis(id="ARG-b", side="Polo passivo", text="Impugnação da parte contrária.", rebuts=["ARG-a"])
    back = thesis(id="ARG-c", rebuts=["ARG-b"])
    assert [w["code"] for w in hearing.weaknesses(arg, [rebutter])] == [
        "sem_prova", "impugnada", "rejeitada", "sem_rebate"]
    assert [w["code"] for w in hearing.weaknesses(arg, [rebutter], [arg, back])] == [
        "sem_prova", "impugnada", "rejeitada"]


def test_modulo_so_chega_ao_modelo_por_generation():
    """Fase 2 (simulate) usa generation.chat, previsto na spec; llm e httpx continuam fora do módulo."""
    assert not {"llm", "httpx"} & set(vars(hearing))


def prep(client, pid, ids):
    return client.post(f"/api/processes/{pid}/hearing/prep", json={"theses": ids})


def test_rota_prep_devolve_o_dossie_com_pontos_fracos(client):
    pid, _, ids = scenario(client)
    response = prep(client, pid, [ids["incident"], ids["fine"]])
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["client"] == "Polo ativo" and report["adversary"] == "Polo passivo"
    assert [t["id"] for t in report["theses"]] == [ids["incident"], ids["fine"]]
    assert [t["id"] for t in report["opposing"]] == [ids["answer"]]
    assert [w["code"] for w in report["weaknesses"][ids["fine"]]] == ["sem_fundamento", "rejeitada"]
    assert report == dossier(client, pid, [ids["incident"], ids["fine"]])


def test_rota_prep_sem_lado_do_cliente_devolve_409(client):
    room = client.post("/api/processes/rooms", json={"title": "Sem lado"}).json()
    text = (ROOT / "data/fixtures/processo-exemplo-inicial.md").read_bytes()
    added = client.post(f"/api/processes/{room['id']}/documents",
                        files={"file": ("inicial.md", text, "text/markdown")},
                        data={"piece": "petição inicial", "side": "Polo ativo"}).json()
    assert added["added"]
    response = prep(client, room["id"], ["ARG-qualquer"])
    assert response.status_code == 409
    assert response.json() == {"detail": "Defina o lado do cliente para simular a audiência."}


def test_rota_prep_recusa_escolha_invalida_com_422(client):
    pid, docs, ids = scenario(client)
    draft = add_thesis(client, pid, docs["petição inicial"], "Polo ativo", "fato", DRAFT)
    assert client.patch(f"/api/arguments/{draft['id']}", json={"confirmed": False}).status_code == 200
    refused = {
        "lista vazia": ([], "Escolha ao menos uma tese para simular."),
        "mais de 5 teses": ([f"ARG-{n}" for n in range(6)], "Escolha no máximo 5 teses para simular."),
        "tese de outro polo": ([ids["answer"]],
                               f"Tese de outro polo: {ids['answer']}. Escolha teses do polo do cliente."),
        "tese não confirmada": ([draft["id"]],
                                f"Tese não confirmada: {draft['id']}. Confirme a tese antes de simular."),
        "tese inexistente": (["ARG-inexistente"], "Tese inexistente nesta sala: ARG-inexistente."),
    }
    for case, (theses, detail) in refused.items():
        response = prep(client, pid, theses)
        assert response.status_code == 422, case
        assert response.json() == {"detail": detail}, case


def test_rota_prep_sem_provedor_aprovado_responde_200_e_nao_transmite(client, monkeypatch):
    pid, _, ids = scenario(client)
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "")
    with client.engine.begin() as conn:
        before = Store(conn).count("transmissions")
    response = prep(client, pid, [ids["incident"]])
    assert response.status_code == 200, response.text
    with client.engine.begin() as conn:
        assert Store(conn).count("transmissions") == before


def thesis(**fields):
    base = {"id": "ARG-teste", "side": "Polo ativo", "kind": "fato", "text": "Tese de teste.", "citations": [],
            "evidence": [], "rebuts": [], "law": [], "ruled": None, "status": "alegada"}
    return {**base, **fields}
