import time
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth
from backend.app import consistency, jev, legal, main
from backend.app import processes
from backend.app.corpus import Corpus
from backend.app.corpus_build import build
from backend.app.generation import CITATION
from backend.app.main import create_app
from backend.app.processes import extract, parse_cnj, split
from backend.app.store import MAIN, ROOT

CC = "lex:federal:leis-ordinarias:2002:lei-10406-2002-01-10"
CC_1916 = "lex:federal:leis-ordinarias:1916:lei-3071-1916-01-01"
LGPD = "lex:federal:leis-ordinarias:2018:lei-13709-2018-08-14"
CPC = "lex:federal:leis-ordinarias:2015:lei-13105-2015-03-16"
SUMULA_54 = "lex:jurisprudencia:stj:sumulas:sumula-54"
SAMPLE = (ROOT / "data/fixtures/processo-exemplo.md").read_text(encoding="utf-8")


def law(title, number, day, body, revoked=False):
    header = [f'titulo: "{title}"', 'tipo: "Lei Ordinária"', f'numero: "{number}"', f"data: {day}",
              f'ementa: "{title}"', f"revogada: {'true' if revoked else 'false'}"]
    return "---\n" + "\n".join(header) + f"\n---\n# {title}\n\n{body}\n"


def sumula(number, text):
    return (f'---\ntitulo: "Súmula nº {number} do STJ"\ntribunal: "STJ"\ntipo: "Súmula"\nnumero: "{number}"\n'
            f"data: 1992-09-24\nrevogada: false\n---\n# Súmula nº {number} do STJ\n\nEnunciado\n{text}\n\nÓrgão Julgador\nCORTE\n")


FILES = {
    "federal/leis-ordinarias/2002/lei-10406-2002-01-10.md": law(
        "Lei nº 10.406 de 10/01/2002", "10406", "2002-01-10",
        "**Art. 405.** Contam-se os juros de mora desde a citação inicial.\n\n"
        "**Art. 412.** O valor da cominação imposta na cláusula penal não pode exceder o da obrigação principal.\n\n"
        "**Art. 413.** A penalidade deve ser reduzida eqüitativamente pelo juiz se a obrigação principal tiver sido "
        "cumprida em parte, ou se o montante da penalidade for manifestamente excessivo.\n\n"
        "**Art. 2.045.** Revogam-se a Lei nº 3.071, de 1º de janeiro de 1916 - Código Civil.\n"),
    "federal/leis-ordinarias/1916/lei-3071-1916-01-01.md": law(
        "Lei nº 3.071 de 01/01/1916", "3071", "1916-01-01",
        "**Art. 924.** Quando se cumprir em parte a obrigação, poderá o juiz reduzir proporcionalmente a pena.\n",
        revoked=True),
    "federal/leis-ordinarias/2018/lei-13709-2018-08-14.md": law(
        "Lei nº 13.709 de 14/08/2018", "13709", "2018-08-14",
        "**Art. 39.** O operador deverá realizar o tratamento segundo as instruções fornecidas pelo controlador.\n\n"
        "**Art. 46.** Os agentes de tratamento devem adotar medidas de segurança.\n\n"
        "**Art. 47.** Os agentes de tratamento obrigam-se a garantir a segurança da informação.\n\n"
        "**Art. 48.** O controlador deverá comunicar à autoridade nacional e ao titular a ocorrência de incidente "
        "de segurança.\n"),
    "federal/leis-ordinarias/2015/lei-13105-2015-03-16.md": law(
        "Lei nº 13.105 de 16/03/2015", "13105", "2015-03-16",
        "**Art. 85.** A sentença condenará o vencido a pagar honorários.\n\n"
        "**Art. 335.** O réu poderá oferecer contestação no prazo de 15 (quinze) dias.\n\n"
        "**Art. 1.046.** Ficando revogada a Lei nº 5.869, de 11 de janeiro de 1973.\n"),
    "federal/leis-ordinarias/1973/lei-5869-1973-01-11.md": law(
        "Lei nº 5.869 de 11/01/1973", "5869", "1973-01-11",
        "**Art. 300.** Compete ao réu alegar, na contestação, toda a matéria de defesa.\n", revoked=True),
    "jurisprudencia/stj/sumulas/sumula-54.md": sumula(54, "OS JUROS MORATORIOS FLUEM A PARTIR DO EVENTO DANOSO."),
    "jurisprudencia/stj/sumulas/sumula-43.md": sumula(43, "INCIDE CORRECAO MONETARIA SOBRE DIVIDA POR ATO ILICITO."),
}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("acervo-processos")
    for relative, text in FILES.items():
        file = root / "leis" / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    build(root / "leis", root / "leis.duckdb", workers=1, log=lambda _: None)
    item = Corpus(root / "leis.duckdb", root / "leis")
    yield item
    item.close()


@pytest.fixture
def client(tmp_path, corpus, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")
    with TestClient(create_app(create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}"), corpus)) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        yield test


def capture(monkeypatch):
    calls = []

    def generate(task, date, documents, **options):
        calls.append({"task": task, "documents": documents, **options})
        lex = [d["id"] for d in documents if d["id"].startswith("LEX")]
        cited = [documents[0]["id"], *lex[:1]]
        return {"status": "generated", "provider": "NeuraLake", "answer": " ".join(f"[{i}]" for i in cited),
                "sources": cited}

    monkeypatch.setattr(main, "synthesize", generate)
    return calls


def test_cnj_number_is_validated_and_decoded():
    main_number, numbers = parse_cnj("Processo 1023456-79.2025.8.26.0100 e apenso 1023456-11.2025.8.26.0100")
    assert main_number["valid"] and main_number["court"] == "TJSP" and main_number["segment"] == "Justiça Estadual"
    assert [n["valid"] for n in numbers] == [True, False] and numbers[1]["expected_check"] == "79"
    assert parse_cnj("00008323520184013202")[0]["court"] == "TRF1"


def test_references_assign_articles_aliases_and_precedents():
    norms, precedents = legal.references(
        "Os arts. 412 a 414 do CC e o art. 924 do Código Civil de 1916; Lei nº 13.709/2018, art. 48. "
        "Súmula 54 do STJ, Súmula Vinculante 10 e Tema 1.046 do STF.")
    found = {n["ref"]: n["articles"] for n in norms}
    assert found[("lei", 10406, 2002)] == ["Art. 412", "Art. 413", "Art. 414"]
    assert found[("lei", 3071, 1916)] == ["Art. 924"]
    assert found[("lei", 13709, 2018)] == ["Art. 48"]
    assert [p["id"] for p in precedents] == [
        SUMULA_54, "lex:jurisprudencia:stf:sumulas-vinculantes:sumula-vinculante-10",
        "lex:jurisprudencia:stf:repercussao-geral:tema-1046"]
    # Norma colada antes do artigo (estilo comum em respostas geradas) e "Código Civil 1916" sem "de".
    norms, _ = legal.references("Revogados: CPC/1973 Art. 300, Código Civil 1916 Art. 924.")
    assert {n["ref"]: n["articles"] for n in norms} == {("lei", 5869, 1973): ["Art. 300"], ("lei", 3071, 1916): ["Art. 924"]}
    # A norma da frase seguinte não recebe os artigos da anterior.
    norms, _ = legal.references("Fonte: citações dos arts. 412 e 413.\n\n1. A LGPD não contém Art. 72.")
    assert {n["ref"]: n["articles"] for n in norms} == {("lei", 13709, 2018): ["Art. 72"]}


def test_extraction_from_sample_without_corpus():
    sections = split(SAMPLE)
    info = extract(SAMPLE, sections)
    assert "IV – DOS PEDIDOS" in sections and info["piece"] == "contestação"
    assert info["value"] == {"amount": 160000.0, "text": "R$ 160.000,00"}
    assert [(p["side"], p["name"]) for p in info["parties"]] == [
        ("Polo ativo", "Nexora Serviços Financeiros S.A."), ("Polo passivo", "DataCloud Tecnologia Ltda.")]
    assert [p["cnpj"] for p in info["parties"]] == [None, "00.000.000/0001-00"]
    assert info["timeline"][0]["date"] == "2024-03-15" and len(info["timeline"]) == 8
    assert info["deadlines"][0]["amount"] == 15 and "dias úteis" in info["deadlines"][0]["unit"]
    assert len(info["requests"]) == 5 and info["requests"][1].startswith("subsidiariamente")


def test_party_cnpj_on_header_line_is_not_part_of_the_name():
    header = "Autor: Alfa Comércio Ltda. — CNPJ 11.111.111/0001-11\nRé: Beta Serviços S.A. (CNPJ 22.222.222/0001-22)\n"
    assert [(p["name"], p["cnpj"]) for p in extract(header, split(header))["parties"]] == [
        ("Alfa Comércio Ltda.", "11.111.111/0001-11"), ("Beta Serviços S.A.", "22.222.222/0001-22")]


def test_generation_accepts_law_and_process_citations():
    found = CITATION.findall("Ver [LEX-2], [DOC-PROC-9ebcad7827 III] e [DOC-APR-CTR-2026-042-v2-finance].")
    assert found == ["LEX-2", "DOC-PROC-9ebcad7827", "DOC-APR-CTR-2026-042-v2-finance"]


def test_sample_process_checks_citations_and_links_graph(client):
    item = client.post("/api/processes/sample").json()
    assert item["number"] == "1023456-79.2025.8.26.0100" and item["cnj"]["valid"]
    kinds = {a["kind"]: a for a in item["alerts"]}
    assert kinds["norma_revogada"]["successor"]["id"] in (CC, CPC)
    assert {a["norm"] for a in item["alerts"] if a["kind"] == "norma_revogada"} == {
        CC_1916, "lex:federal:leis-ordinarias:1973:lei-5869-1973-01-11"}
    assert kinds["artigo_inexistente"]["norm"] == LGPD and "Art. 72" in kinds["artigo_inexistente"]["title"]
    assert "Súmula 999" in kinds["precedente_nao_localizado"]["title"]
    assert kinds["contrato_em_revisao"]["contract"] == MAIN
    assert {p["id"] for p in item["precedents"]} == {SUMULA_54, "lex:jurisprudencia:stj:sumulas:sumula-43"}
    assert item["precedents"][0]["text"].startswith("Os juros")
    assert set(item["contracts"]) == {"CTR-2024-017", MAIN} and item["suppliers"] == ["DataCloud"]
    graph = client.get(f"/api/graph?root={item['id']}&depth=1").json()
    types = {(e["type"], e["target"]) for e in graph["edges"]}
    assert {("CASE_CITES_NORM", CC), ("CASE_CITES_PRECEDENT", SUMULA_54), ("CASE_INVOLVES_PARTY", "DataCloud"),
            ("CASE_RELATES_TO_CONTRACT", MAIN)} <= types
    listed = client.get("/api/processes").json()
    assert listed[0]["id"] == item["id"] and listed[0]["alerts"]["alta"] == 4


def test_piece_nodes_cite_the_norms_they_use_in_the_graph(client):
    """A peça é nó do grafo: a aresta DOCUMENT_CITES_NORM diz qual peça cita qual norma, além do resumo da sala."""
    item = client.post("/api/processes/sample").json()
    contest = next(d["id"] for d in item["case_documents"] if d["piece"] == "contestação")
    graph = client.get(f"/api/graph?root={contest}&depth=1").json()
    cited = {e["target"] for e in graph["edges"] if e["type"] == "DOCUMENT_CITES_NORM" and e["source"] == contest}
    assert {CC_1916, LGPD} <= cited
    assert all(e["document"] == contest for e in graph["edges"]
               if e["type"] == "DOCUMENT_CITES_NORM" and e["source"] == contest)
    # Reconstruir a sala não duplica as arestas das peças.
    client.post(f"/api/processes/{item['id']}/documents", files={"file": ("x.txt", b"Sem nada.", "text/plain")})
    again = client.get(f"/api/graph?root={contest}&depth=1").json()
    edges = [e["id"] for e in again["edges"] if e["type"] == "DOCUMENT_CITES_NORM" and e["source"] == contest]
    assert len(edges) == len(set(edges))


def test_phase_focus_orders_tabs_and_hides_only_what_is_not_urgent_now(client):
    item = client.post("/api/processes/sample").json()
    assert item["focus"]["phase"] is None and item["focus"]["hide"] == [] and len(item["focus"]["tabs"]) == 7
    done = client.patch(f"/api/processes/{item['id']}", json={"profile": {"phase": "encerrado"}}).json()
    assert done["focus"]["phase"] == "encerrado" and done["focus"]["tabs"][0] == "andamento"
    assert "tese_sem_resposta" in done["focus"]["hide"] and done["focus"]["headline"].startswith("Encerrado")


def test_phase_focus_keeps_every_tab_and_never_hides_overdue_deadlines():
    assert all("prazo_vencido" not in hide for _, hide, _ in processes.PHASE_FOCUS.values())
    assert all(set(tabs) == set(processes.ALL_TABS) for tabs, _, _ in processes.PHASE_FOCUS.values())


def test_contract_review_gets_legal_basis_and_litigation(client):
    empty = client.get(f"/api/contracts/{MAIN}/legal").json()
    assert [b["article"] for b in empty["basis"]["RULE-001"]] == ["Art. 412", "Art. 413"]
    assert empty["basis"]["RULE-001"][1]["text"].startswith("Art. 413. A penalidade")
    assert not empty["alerts"]
    client.post("/api/processes/sample")
    result = client.get(f"/api/contracts/{MAIN}/legal").json()
    kinds = [(a["kind"], a.get("rule")) for a in result["alerts"]]
    assert ("litigio", None) in kinds and ("litigio_fundamento", "RULE-001") in kinds
    rule = client.get("/api/graph?root=RULE-001&depth=1").json()
    assert any(e["type"] == "RULE_BASED_ON_NORM" and e["target"] == CC and e["section"] == "Art. 412"
               for e in rule["edges"])
    findings = {f["field"]: f["status"] for f in client.post(f"/api/contracts/{MAIN}/review", json={}).json()["findings"]}
    assert findings["penalty"] == "NÃO CONFORME" and findings["finance"] == "PENDENTE"


def test_query_adds_law_articles_with_graph_path(client, monkeypatch):
    calls = capture(monkeypatch)
    response = client.post("/api/context/query/stream", json={
        "task": "Qual multa pode ser aplicada ao novo contrato da DataCloud?", "contract": MAIN})
    context, answer = map(json.loads, response.text.splitlines())
    law = {d["id"]: d for d in context["documents"] if d["id"].startswith("LEX")}
    assert [d["ref"]["section"] for d in law.values()][:2] == ["Art. 412", "Art. 413"]
    first = law["LEX-1"]
    assert [s["type"] for s in first["steps"]] == ["RULE_APPLIES_TO", "RULE_BASED_ON_NORM", "NORM_HAS_ARTICLE"]
    assert "Fundamento legal da regra Multa contratual" in first["selection_reasons"]
    assert context["payload"]["sources"]["LEX-1"]["text"].startswith("Lei nº 10.406")
    assert answer["answer"]["documents"][-1]["ref"] == {"id": CC, "section": "Art. 412"}
    assert "LEX-1" in {d["id"] for d in calls[0]["documents"]}
    privacy = client.post("/api/context/query", json={"task": "Quais são os riscos relacionados à proteção de dados?"})
    assert privacy.status_code == 200
    sections = {d["ref"]["section"] for d in calls[-1]["documents"] if d["id"].startswith("LEX")}
    assert sections == {"Art. 39", "Art. 46", "Art. 48"}


def test_explanation_and_process_analysis_use_verified_law(client, monkeypatch):
    calls = capture(monkeypatch)
    penalty = next(f for f in client.post(f"/api/contracts/{MAIN}/review", json={}).json()["findings"]
                   if f["field"] == "penalty")
    result = client.post(f"/api/findings/{penalty['id']}/explain").json()
    assert {d["id"] for d in calls[0]["documents"]} >= {"LEX-1", "LEX-2"}
    assert [b["article"] for b in calls[0]["facts"]["legal_basis"]] == ["Art. 412", "Art. 413"]
    assert result["documents"][-1]["ref"]["id"] == CC
    item = client.post("/api/processes/sample").json()
    analysis = client.post(f"/api/processes/{item['id']}/analyze", json={"mode": "legais"}).json()
    sent = calls[-1]
    assert sent["documents"][0]["id"] == item["documents"][0] and sent["chars"] == 12000
    assert "somente a partir das fontes LEX" in sent["guidance"]
    titles = [d["title"] for d in sent["documents"]]
    assert titles.index("Código Civil de 1916 · Art. 924") < titles.index("Código Civil · Art. 412")
    assert analysis["documents"][0]["id"] == item["documents"][0] and analysis["title"] == "Pontos legais"
    # Toda lei enviada à IA vem de um caminho do grafo que parte do processo.
    legal_items = {d["title"]: d for d in analysis["legal"]}
    successor = legal_items["Código Civil · Art. 2.045"]
    assert successor["origin"] == "sucessor"
    assert [s["type"] for s in successor["steps"]] == ["CASE_CITES_NORM", "NORM_REVOKES_NORM", "NORM_HAS_ARTICLE"]
    rule = next(d for d in analysis["legal"] if d["origin"] == "regra")
    assert [s["type"] for s in rule["steps"]] == [
        "CASE_RELATES_TO_CONTRACT", "RULE_APPLIES_TO", "RULE_BASED_ON_NORM", "NORM_HAS_ARTICLE"]
    assert rule["steps"][0]["id"] == MAIN and rule["title"] == "LGPD · Art. 46"
    assert all(d["steps"][0]["type"].startswith("CASE_") for d in analysis["legal"])
    client.post(f"/api/processes/{item['id']}/analyze", json={"mode": "defesa"})
    assert "polo passivo (DataCloud Tecnologia Ltda.)" in calls[-1]["task"]
    assert {"documento": item["documents"][0], "apresentada_por": "Polo passivo: DataCloud Tecnologia Ltda."} \
        in calls[-1]["facts"]["quem_apresentou_cada_peca"]
    assert client.post(f"/api/processes/{item['id']}/analyze", json={"mode": "parecer"}).status_code == 422
    contracts = client.post(f"/api/processes/{item['id']}/analyze", json={"mode": "contratos"})
    assert contracts.status_code == 200 and "verificacoes_da_revisao" in calls[-1]["facts"]


def test_analysis_flags_law_mentioned_outside_graph_sources(client, monkeypatch):
    def generate(task, date, documents, **options):
        lex = next(d["id"] for d in documents if d.get("ref", {}).get("section") == "Art. 413")
        answer = (f"A defesa invoca o art. 413 do Código Civil [{lex}]. A peça cita CPC/1973 Art. 300, Código Civil "
                  f"1916 Art. 924 e a súmula 54 [{documents[0]['id']}]. Também cabe o art. 186 do Código Civil e a "
                  "Súmula 7 do STJ.")
        return {"status": "generated", "provider": "NeuraLake", "answer": answer, "sources": [documents[0]["id"], lex]}

    monkeypatch.setattr(main, "synthesize", generate)
    item = client.post("/api/processes/sample").json()
    analysis = client.post(f"/api/processes/{item['id']}/analyze", json={"mode": "defesa"}).json()
    assert analysis["unverified"] == ["Código Civil, Art. 186", "Súmula 7 do STJ"]


def pdf(text):
    """PDF mínimo de uma página com texto em Helvetica."""
    stream = f"BT /F1 11 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    body, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def test_uploads_pdf_datajud_and_invalid_number(client):
    pytest.importorskip("pypdf")
    text = "Processo 1023456-11.2025.8.26.0100. Reu: DataCloud Tecnologia Ltda. Aplica-se o art. 413 do Codigo Civil."
    item = client.post("/api/processes", files={"file": ("peca.pdf", pdf(text), "application/pdf")}).json()
    assert item["case_documents"][0]["format"] == ".pdf" and item["alerts"][0]["kind"] == "cnj_invalido"
    assert any(n["id"] == CC for n in item["norms"])
    datajud = {"hits": {"hits": [{"_source": {
        "numeroProcesso": "10234567920258260100", "classe": {"nome": "Procedimento Comum Cível"}, "tribunal": "TJSP",
        "dataAjuizamento": "2025-01-20T00:00:00.000Z",
        "movimentos": [{"nome": "Citação", "dataHora": "2025-02-14T10:00:00.000Z"},
                       {"nome": "Distribuição", "dataHora": "2025-01-20T09:00:00.000Z"}]}}]}}
    item = client.post("/api/processes", files={"file": ("datajud.json", json.dumps(datajud), "application/json")}).json()
    assert item["number"] == "1023456-79.2025.8.26.0100" and item["classe"] == "Procedimento Comum Cível"
    assert [t["date"] for t in item["timeline"]] == ["2025-01-20", "2025-01-20", "2025-02-14"]
    assert any("Distribuição" in t["text"] for t in item["timeline"])
    assert client.post("/api/processes", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 415


def test_processes_work_without_corpus(tmp_path, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "")
    app = create_app(create_engine(f"sqlite:///{tmp_path / 'x.sqlite'}"), Corpus(tmp_path / "missing.duckdb"))
    with TestClient(app) as test:
        test.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        item = test.post("/api/processes/sample").json()
        assert not item["corpus"] and not item["norms"] and item["unresolved"]
        assert [a["kind"] for a in item["alerts"]] == ["contrato_em_revisao"]
        result = test.get(f"/api/contracts/{MAIN}/legal").json()
        assert not result["available"] and result["alerts"][0]["kind"] == "litigio"
        assert test.post(f"/api/processes/{item['id']}/analyze", json={"mode": "resumo"}).status_code == 503


ARGUMENTS_BY_SIDE = {
    "acusação": [
        {"argumento": "A autora pretende a multa de 20% prevista no contrato.",
         "premissas": ["O contrato CTR-2024-017 prevê multa de 20%."], "secao": "I – SÍNTESE DA INICIAL", "artigos": []},
        {"argumento": "Item de seção inexistente.", "premissas": ["Fato."], "secao": "Seção inventada", "artigos": []},
        {"argumento": "Tese sem premissa.", "premissas": [], "secao": "I – SÍNTESE DA INICIAL", "artigos": []},
    ],
    "defesa": [
        {"argumento": "A cláusula penal deve ser reduzida, nos termos do art. 413 do Código Civil.",
         "premissas": ["A multa corresponde a 20% do valor da obrigação."],
         "secao": "III.2 – DA CLÁUSULA PENAL MANIFESTAMENTE EXCESSIVA", "artigos": []},
        {"argumento": "Juros de mora desde a citação.", "premissas": ["Não houve citação anterior à ação."],
         "secao": "III.3 – DOS JUROS E DA CORREÇÃO MONETÁRIA", "artigos": ["Art. 405 do Código Civil"]},
    ],
}


def fake_extraction(monkeypatch, answers=ARGUMENTS_BY_SIDE):
    """Substitui a chamada à NeuraLake: devolve o JSON de cada lado conforme o prompt recebido."""
    calls = []

    def chat(messages, **options):
        calls.append({"system": messages[0]["content"], "purpose": options.get("purpose")})
        side = "acusação" if "polo ativo" in messages[0]["content"] else "defesa"
        return json.dumps(answers[side], ensure_ascii=False)

    monkeypatch.setattr(consistency, "chat", chat)
    return calls


def premise(text):
    return {"texto": text, "resultado": "não verificado", "probabilidade": None, "confianca": None,
            "fonte": None, "revisar": True}


def test_cnpj_check_digits_follow_the_receita_rule():
    assert consistency.cnpj_ok("11.222.333/0001-81")
    assert not consistency.cnpj_ok("00.000.000/0001-00")
    assert not consistency.cnpj_ok("11.222.333/0001-82")
    assert not consistency.cnpj_ok("11111111111111")
    assert not consistency.cnpj_ok("")


def test_internal_checks_on_sample_flag_cnpj_penalty_base_and_unfounded_requests(client):
    item = client.post("/api/processes/sample").json()
    checks = {c["titulo"]: c for c in consistency.internal_checks(item, SAMPLE)}
    assert checks["Número CNJ"]["status"] == "ok" and checks["Valor da causa"]["status"] == "ok"
    assert checks["Base da multa não declarada"]["status"] == "atencao"
    assert "R$ 800.000,00" in checks["Base da multa não declarada"]["detalhe"]
    assert checks["CNPJ de DataCloud Tecnologia Ltda. com dígito verificador inválido"]["status"] == "falha"
    assert checks["3 de 5 pedidos sem fundamento citado"]["status"] == "atencao"
    assert "pericial sobre os registros do incidente" in checks["3 de 5 pedidos sem fundamento citado"]["detalhe"]
    assert checks["Datas da peça"]["status"] == "ok"
    assert checks["CPC/1973 (Art. 300): norma revogada"]["status"] == "falha"
    assert checks["Súmula 999 do STJ: precedente não localizado no acervo"]["categoria"] == "Precedentes"


def test_internal_checks_compare_penalty_and_dates_with_declared_values():
    record = {"value": {"amount": 20000.0, "text": "R$ 20.000,00"}, "parties": [], "requests": [], "alerts": []}
    text = "O valor do contrato R$ 100.000,00 gerou multa de 20% sobre o valor. Atos de 05/03/2024 e 31 de fevereiro de 2024."
    checks = {c["titulo"]: c for c in consistency.internal_checks(record, text)}
    assert checks["Multa de 20% sobre o valor do contrato"]["status"] == "ok"
    assert checks["Datas que não existem no calendário"]["status"] == "falha"
    assert "31 de fevereiro de 2024" in checks["Datas que não existem no calendário"]["detalhe"]
    record["value"]["amount"] = 15000.0
    checks = {c["titulo"]: c for c in consistency.internal_checks(record, text)}
    assert checks["Multa de 20% sobre o valor do contrato"]["status"] == "falha"
    assert "R$ 20.000,00" in checks["Multa de 20% sobre o valor do contrato"]["detalhe"]


def test_law_status_reads_the_corpus_state_of_each_citation(client):
    item = client.post("/api/processes/sample").json()
    statuses = {}
    for citation in ["Art. 924 do Código Civil de 1916", "Art. 413 do Código Civil", "Art. 72 da LGPD",
                     "Súmula 999 do STJ", "Súmula 54 do STJ", "Enunciado interno da equipe"]:
        hits = consistency.law_status({"artigos": [citation]}, item)
        statuses[citation] = [(h["norma"], h["artigo"], h["status"]) for h in hits]
    assert statuses["Art. 924 do Código Civil de 1916"] == [("Código Civil de 1916", "Art. 924", "revogada")]
    assert statuses["Art. 413 do Código Civil"] == [("Código Civil", "Art. 413", "sem revogação registrada")]
    assert statuses["Art. 72 da LGPD"] == [
        ("LGPD", "Art. 72", "artigo não localizado no texto da norma")]
    assert statuses["Súmula 999 do STJ"][0][2] == "precedente não localizado no acervo"
    assert statuses["Súmula 54 do STJ"][0][2] == "sem revogação registrada"
    twice = consistency.law_status({"artigos": ["Art. 72 da LGPD", "LGPD, Art. 72"]}, item)
    assert [h["artigo"] for h in twice] == ["Art. 72"]
    assert statuses["Enunciado interno da equipe"] == [
        ("Enunciado interno da equipe", None, "não reconhecida como norma")]


def test_extraction_keeps_valid_items_and_links_articles_from_thesis(monkeypatch):
    calls = fake_extraction(monkeypatch)
    sections = processes.split(SAMPLE)
    record = processes.extract(SAMPLE, sections)
    arguments = consistency.extract(SAMPLE, sections, record, "chave-de-teste")
    assert len(calls) == 2 and all(c["purpose"] == "consistência · argumentos" for c in calls)
    assert [(a["id"], a["lado"]) for a in arguments] == [("ARG-1", "acusação"), ("ARG-2", "defesa"), ("ARG-3", "defesa")]
    assert "Seção inventada" not in {a["secao"] for a in arguments}
    reduction = arguments[1]
    assert "Código Civil, Art. 413" in reduction["artigos"] and reduction["origem_artigos"] == "tese"
    interest = arguments[2]
    assert interest["artigos"] == ["Art. 405 do Código Civil"] and interest["origem_artigos"] == "tese"


def scripted_extraction(monkeypatch, replies):
    """Respostas por lado, uma por chamada, na ordem recebida; a última se repete. Devolve a contagem de chamadas."""
    calls = {"acusação": 0, "defesa": 0}

    def chat(messages, **options):
        side = "acusação" if "polo ativo" in messages[0]["content"] else "defesa"
        options_for_side = replies[side]
        reply = options_for_side[min(calls[side], len(options_for_side) - 1)]
        calls[side] += 1
        return json.dumps(reply, ensure_ascii=False)

    monkeypatch.setattr(consistency, "chat", chat)
    return calls


def test_empty_side_is_retried_and_text_premises_are_accepted(monkeypatch):
    section = "III.2 – DA CLÁUSULA PENAL MANIFESTAMENTE EXCESSIVA"
    calls = scripted_extraction(monkeypatch, {
        "acusação": [ARGUMENTS_BY_SIDE["acusação"][:1]],
        "defesa": [[{"argumento": "Tese sem premissa.", "premissas": [], "secao": section, "artigos": []}],
                   [{"argumento": "Multa excessiva.", "premissas": "A multa é de 20% do valor.", "secao": section,
                     "artigos": "Art. 413 do Código Civil"}]]})
    sections = processes.split(SAMPLE)
    arguments = consistency.extract(SAMPLE, sections, processes.extract(SAMPLE, sections))
    assert calls == {"acusação": 1, "defesa": 2}
    defense = [a for a in arguments if a["lado"] == "defesa"]
    assert [a["argumento"] for a in defense] == ["Multa excessiva."]
    assert defense[0]["premissas"] == ["A multa é de 20% do valor."]
    assert defense[0]["artigos"] == ["Art. 413 do Código Civil"]


def test_missing_side_is_reported_as_partial_layer_one(client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_JEV", "")
    scripted_extraction(monkeypatch, {"acusação": [ARGUMENTS_BY_SIDE["acusação"]], "defesa": [[]]})
    item = client.post("/api/processes/sample").json()
    result = consistency.run(item, {"content": SAMPLE, "sections": processes.split(SAMPLE)}, [])
    assert result["camada_1"]["status"] == "parcial" and result["camada_1"]["argumentos"] == 1
    assert "defesa" in result["camada_1"]["motivo"]


def test_article_links_fall_back_to_the_section_text(monkeypatch):
    answers = {"acusação": [], "defesa": [{"argumento": "Redução da cláusula penal.",
                                           "premissas": ["A multa é de 20%."], "secao": "Mérito", "artigos": []}]}
    fake_extraction(monkeypatch, answers)
    sections = {"Mérito": "A redução decorre do art. 413 do Código Civil e da equidade."}
    arguments = consistency.extract("", sections, {"piece": "contestação", "parties": []})
    assert arguments[0]["artigos"] == ["Código Civil, Art. 413"] and arguments[0]["origem_artigos"] == "seção"


def test_run_reports_layer_one_failure_and_keeps_internal_checks(client, monkeypatch):
    monkeypatch.setattr(consistency, "chat", lambda messages, **options: "Não consegui analisar a peça.")
    item = client.post("/api/processes/sample").json()
    result = consistency.run(item, {"content": SAMPLE, "sections": processes.split(SAMPLE)}, [])
    assert result["camada_1"]["status"] == "indisponível" and result["argumentos"] == []
    assert result["camada_2"]["status"] == "não executada"
    assert result["camada_3"]["verificações"]


def test_jev_is_off_by_default_and_leaves_premises_unverified(monkeypatch):
    monkeypatch.setenv("LEXGRAPH_JEV", "")
    arguments = [{"id": "ARG-4", "lado": "defesa", "premissas": [premise("Comunicação em 72 horas.")]}]
    assert consistency.verify(arguments, [])["status"] == "desativada"
    assert arguments[0]["premissas"][0]["resultado"] == "não verificado"


def test_jev_maps_verdict_confidence_and_source_when_enabled(monkeypatch):
    monkeypatch.setenv("LEXGRAPH_JEV", "1")
    monkeypatch.setenv("TYPESAFE_API_KEY", "chave-de-teste")
    found = [{"id": "DOC-1", "title": "Relatório de incidente", "status": "vigente", "content": "Ciência em 2/9/2024."}]
    arguments = [{"id": "ARG-4", "lado": "defesa", "premissas": [
        premise("Comunicação em 72 horas."), premise("Comunicação no mesmo dia."), premise("Multa de 20%.")]}]
    seen = {}

    def ask(state, questions, key):
        seen.update(state=state, questions=questions, key=key)
        scores = {"compatível": 0.91, "contraditório": 0.05, "sem evidência": 0.04}
        return {
            "ARG-4-P1-R": {"choice": "compatível", "probabilities": scores, "confidence": 0.83},
            "ARG-4-P1-F": {"choice": "DOC-1"},
            "ARG-4-P2-R": {"choice": "contraditório", "probabilities": {**scores, "contraditório": 0.7}, "confidence": 0.5},
            "ARG-4-P2-F": {"choice": "nenhuma"},
            "ARG-4-P3-R": {"choice": "sem evidência", "probabilities": {**scores, "sem evidência": 0.8}, "confidence": 0.9},
            "ARG-4-P3-F": {"choice": "nenhuma"},
        }

    monkeypatch.setattr(jev, "ask", ask)
    result = consistency.verify(arguments, found)
    assert result == {"status": "concluída", "perguntas": 6, "motivo": None}
    assert seen["key"] == "chave-de-teste" and "[DOC-1] Relatório de incidente" in seen["state"]
    assert set(seen["questions"]) == {f"ARG-4-P{i}-{k}" for i in (1, 2, 3) for k in "RF"}
    assert "nenhuma" in seen["questions"]["ARG-4-P1-F"]["criteria"]
    first, second, third = arguments[0]["premissas"]
    assert (first["resultado"], first["probabilidade"], first["confianca"]) == ("compatível", 0.91, 0.83)
    assert first["fonte"] == {"id": "DOC-1", "titulo": "Relatório de incidente"} and first["revisar"] is False
    assert second["fonte"] is None and second["revisar"] is True
    assert (third["resultado"], third["revisar"]) == ("sem evidência", False)


def test_jev_failures_are_reported_as_layer_status(monkeypatch):
    monkeypatch.setenv("LEXGRAPH_JEV", "1")
    monkeypatch.setenv("TYPESAFE_API_KEY", "")
    arguments = [{"id": "ARG-1", "lado": "acusação", "premissas": [premise("Fato.")]}]
    assert consistency.verify(arguments, [])["motivo"] == "TYPESAFE_API_KEY não configurada."
    monkeypatch.setenv("TYPESAFE_API_KEY", "chave-de-teste")

    def refused(state, questions, key):
        raise jev.JevError("Jev respondeu HTTP 401: chave inválida.")

    monkeypatch.setattr(jev, "ask", refused)
    result = consistency.verify(arguments, [])
    assert result["status"] == "indisponível" and "chave inválida" in result["motivo"]


def test_jev_client_maps_http_errors_to_readable_reasons(monkeypatch):
    request = httpx.Request("POST", jev.ENDPOINT)
    monkeypatch.setattr(jev.httpx, "post", lambda *a, **k: httpx.Response(429, request=request))
    with pytest.raises(jev.JevError, match="HTTP 429: limite de taxa excedido"):
        jev.ask("texto", {}, "chave")
    body = {"answers": {"Q": {"choice": "compatível"}}}
    monkeypatch.setattr(jev.httpx, "post", lambda *a, **k: httpx.Response(200, json=body, request=request))
    assert jev.ask("texto", {"Q": {}}, "chave") == {"Q": {"choice": "compatível"}}


def wait_job(client, job_id):
    """Espera a tarefa em segundo plano terminar (a execução é uma thread do processo)."""
    for _ in range(400):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("concluída", "erro"):
            return job
        time.sleep(0.05)
    raise AssertionError("tarefa não terminou")


def test_consistency_endpoint_stores_result_and_repeats_without_error(client, monkeypatch):
    monkeypatch.setenv("LEXGRAPH_JEV", "")
    fake_extraction(monkeypatch)
    item = client.post("/api/processes/sample").json()
    first = client.post(f"/api/processes/{item['id']}/consistency")
    assert first.status_code == 202
    job = wait_job(client, first.json()["id"])
    assert job["status"] == "concluída", job
    data = job["result"]
    assert data["camada_1"]["status"] == "concluída" and data["camada_1"]["argumentos"] == 3
    assert data["camada_2"]["status"] == "desativada"
    assert len(data["argumentos"]) == 3 and data["argumentos"][0]["id"] == "ARG-1"
    again = client.post(f"/api/processes/{item['id']}/consistency")
    assert again.status_code == 202 and again.json()["id"] == first.json()["id"]
    stored = client.get(f"/api/processes/{item['id']}").json()
    assert stored["consistency"]["camada_1"]["argumentos"] == 3 and stored["number"] == item["number"]


def test_consistency_endpoint_requires_neuralake_key(client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "")
    item = client.post("/api/processes/sample").json()
    assert client.post(f"/api/processes/{item['id']}/consistency").status_code == 503
