from contextlib import asynccontextmanager, contextmanager
from datetime import date
from hashlib import sha256
import json
from urllib.parse import quote
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from .context import (
    DISCOVERY_QUESTION, QUESTIONS, benchmark, generation_documents, graph, graph_entity, normalize, retrieve, search,
)
from .generation import api_key, context_payload, synthesize
from .ingestion import IngestionError, MAX_UPLOAD_BYTES, parse_upload
from .rules import PENDING, active, evaluate, impact, live_rules, review, valid
from .seed import save_exception, save_version, seed
from .store import DATE, MAIN, RELATIONS, ROOT, ROLES, TYPES, Store, engine, metadata

FIXTURE_FILENAME = "documents.json"
FIXTURE_PAYLOAD = (ROOT / "data/fixtures" / FIXTURE_FILENAME).read_bytes()
FIXTURE_IDS = {item["id"] for item in json.loads(FIXTURE_PAYLOAD)}
FIXTURE_ORIGINAL = {"filename": FIXTURE_FILENAME, "media_type": "application/json", "kind": "fixture",
                    "sha256": sha256(FIXTURE_PAYLOAD).hexdigest(), "bytes": len(FIXTURE_PAYLOAD)}


def document_original(document):
    original = document.get("original")
    if not original and document["id"] in FIXTURE_IDS:
        original = FIXTURE_ORIGINAL
    if not original:
        return None
    url = f"/api/documents/{document['id']}/original"
    return {**original, "url": url, "download_url": f"{url}?download=true"}


def present_document(document):
    return {**document, "original": document_original(document),
            "section_pages": document.get("section_pages", {})}


def create_app(db=engine):
    @contextmanager
    def session(write=False):
        with db.begin() as conn:
            if write:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            yield Store(conn)

    @asynccontextmanager
    async def lifespan(_):
        metadata.create_all(db)
        with session(True) as s:
            if not s.get("simulation_state", "state"):
                seed(s)
        yield

    app = FastAPI(title="LexGraph", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.get("/docs", include_in_schema=False)
    def swagger():
        return get_swagger_ui_html(openapi_url="/openapi.json", title="LexGraph · API",
                                   swagger_js_url="/docs/assets/swagger-ui-bundle.js",
                                   swagger_css_url="/docs/assets/swagger-ui.css",
                                   swagger_favicon_url="/docs/assets/favicon-32x32.png")

    @app.get("/docs/assets/{name}", include_in_schema=False)
    def swagger_asset(name: str):
        if name not in ("swagger-ui-bundle.js", "swagger-ui.css", "favicon-32x32.png"):
            raise HTTPException(404)
        file = ROOT / "frontend/node_modules/swagger-ui-dist" / name
        if not file.is_file():
            raise HTTPException(404, "Instale as dependências do frontend para abrir o Swagger local.")
        return FileResponse(file)

    def get(s, table, id):
        item = s.get(table, id)
        if not item:
            raise HTTPException(404, f"Registro indisponível: {id}")
        return item

    def authorize(actor, allowed):
        if actor not in allowed:
            raise HTTPException(403, "Perfil simulado sem autoridade para esta ação.")

    def require_review(contract):
        if contract["status"] != "em revisão":
            raise HTTPException(409, "Esta ação exige um contrato em revisão.")

    def decision(s, contract, actor, title, document, basis):
        id = "DEC-" + uuid4().hex[:12]
        record = s.put("decisions", id, contract=contract["id"], version=contract["current"],
                       actor=actor, date=DATE, title=title, document=document)
        s.node(id, "Decision", title, document=document)
        for target in [contract["id"], actor, *basis]:
            s.edge(id, target, "DECISION_BASED_ON", document, method="decisão humana")
        s.edge(document, id, "DOCUMENT_SUPPORTS", document, method="decisão humana")
        return record

    @app.get("/api/health", tags=["Simulação"])
    def health():
        with session() as s:
            get(s, "simulation_state", "state")
        return {"status": "ok"}

    @app.get("/api/demo/state", tags=["Simulação"])
    def state():
        return {"date": DATE, "roles": ROLES, "main": MAIN, "questions": QUESTIONS,
                "synthetic": True, "discovery_question": DISCOVERY_QUESTION}

    @app.post("/api/demo/reset", tags=["Simulação"])
    def reset(data: Reset):
        if not data.confirm:
            raise HTTPException(400, "Confirme a restauração do cenário.")
        with session(True) as s:
            s.clear()
            seed(s)
        return state()

    @app.get("/api/dashboard", tags=["Simulação"])
    def dashboard():
        with session() as s:
            counts = {t: len(s.all(t)) for t in ("documents", "sources", "entities", "relationships", "exceptions")}
            contracts = s.all("contracts")
            return {**counts, "contracts": sum(c["status"] != "encerrado" for c in contracts),
                    "policies": len(active(s)), "pending": sum(c["status"] == "em revisão" and not c.get("ready")
                                                              for c in contracts),
                    "activity": s.all("audit_events")[-6:][::-1], "date": DATE}

    @app.get("/api/sources", tags=["Conhecimento"])
    def sources():
        with session() as s:
            documents = s.all("documents")
            return [{**item, "count": sum(d["source"] == item["id"] for d in documents)} for item in s.all("sources")]

    @app.get("/api/documents", tags=["Conhecimento"])
    def documents(q: str = "", source: str = "", status: str = "", type: str = ""):
        with session() as s:
            rows = [d for d, _ in search(s, q)] if q.strip() else s.all("documents")
            links = [e for e in s.all("relationships") if e["type"] == "DOCUMENT_MENTIONS"]
            return [{**present_document(d), "entities": [e["target"] for e in links if e["source"] == d["id"]]}
                    for d in rows if all(not value or d[key] == value
                    for key, value in (("source", source), ("status", status), ("type", type)))]

    @app.post("/api/documents/upload", tags=["Conhecimento"])
    def upload(file: UploadFile = File(...)):
        payload = file.file.read(MAX_UPLOAD_BYTES + 1)
        try:
            parsed = parse_upload(file.filename, payload)
        except IngestionError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc
        with session(True) as s:
            result = s.document_by_original_hash(parsed.sha256)
            duplicate = result is not None
            if result is None:
                original = {"filename": parsed.filename, "media_type": parsed.media_type, "kind": "upload",
                            "sha256": parsed.sha256, "bytes": len(payload)}
                info = {"format": parsed.extension, "bytes": len(payload), "page_count": parsed.page_count,
                        "warnings": parsed.warnings, "suggested_type": parsed.suggested_type}
                result = s.ingest("UP-" + uuid4().hex[:12], parsed.sections, content=parsed.content,
                                  section_pages=parsed.section_pages, original=original, method="extração",
                                  title=parsed.filename[:255], source="upload", type="Desconhecido",
                                  author="Desconhecido", date=DATE, start=None, end=None,
                                  status="classificação pendente", version=1, authority=0, metadata=info)
                s.save_original(result["id"], parsed.sha256, payload)
            links = sum(e["source"] == result["id"] and e["type"] == "DOCUMENT_MENTIONS"
                        for e in s.all("relationships"))
            return {**present_document(result), "ingestion": {**result["metadata"],
                    "sections": len(result["sections"]), "linked_entities": links,
                    "indexed": bool(result["content"].strip()), "audited": True, "duplicate": duplicate}}

    @app.get("/api/documents/{id}", tags=["Conhecimento"])
    def document(id: str):
        with session() as s:
            item = get(s, "documents", id)
            return {**present_document(item), "relationships": [e for e in s.all("relationships") if e["document"] == id],
                    "history": [a for a in s.all("audit_events") if a["entity"] == id]}

    @app.get("/api/documents/{id}/original", tags=["Conhecimento"])
    def original_file(id: str, download: bool = False):
        with session() as s:
            original = document_original(get(s, "documents", id))
            if not original:
                raise HTTPException(404, "Este registro não tem um arquivo original disponível.")
            payload = FIXTURE_PAYLOAD if original["kind"] == "fixture" else s.original(id)
        if payload is None:
            raise HTTPException(404, "Arquivo original indisponível.")
        disposition = "attachment" if download else "inline"
        media_type = "text/plain" if original["media_type"] == "text/markdown" else original["media_type"]
        return Response(payload, media_type=media_type, headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(original['filename'], safe='')}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        })

    @app.get("/api/contracts", tags=["Contratos"])
    def contracts():
        with session() as s:
            return [{**c, **get(s, "contract_versions", c["current"])["fields"]} for c in s.all("contracts")]

    @app.get("/api/contracts/{id}", tags=["Contratos"])
    def contract(id: str):
        with session() as s:
            c = get(s, "contracts", id)
            return {**c, "version": get(s, "contract_versions", c["current"]),
                    "approvals": [a for a in s.all("approvals") if a["contract"] == id],
                    "reviews": [r for r in s.all("reviews") if r["contract"] == id]}

    @app.get("/api/contracts/{id}/versions", tags=["Contratos"])
    def versions(id: str):
        with session() as s:
            get(s, "contracts", id)
            return sorted((v for v in s.all("contract_versions") if v["contract"] == id), key=lambda v: v["number"])

    @app.post("/api/contracts/{id}/review", tags=["Contratos"])
    def run_review(id: str, data: Actor):
        authorize(data.actor, ROLES)
        with session(True) as s:
            return review(s, get(s, "contracts", id), data.actor)

    @app.post("/api/contracts/{id}/versions", tags=["Contratos"])
    def revise(id: str, data: Actor):
        authorize(data.actor, ("mariana",))
        with session(True) as s:
            c = get(s, "contracts", id)
            require_review(c)
            current = get(s, "contract_versions", c["current"])
            if id != MAIN or current["number"] != 1:
                raise HTTPException(409, "A versão revisada de demonstração só pode ser recebida uma vez.")
            doc = get(s, "documents", current["document"])
            sections = {**doc["sections"],
                        "4": doc["sections"]["4"].replace("20%", "12%"),
                        "5": "Integra este contrato o anexo de proteção de dados. A DataCloud processará dados para hospedagem e disponibilização do serviço, sob instruções da Nexora e com acesso restrito.",
                        "6": doc["sections"]["6"].replace("72", "24")}
            doc_id = "DOC-010-R2"
            s.ingest(doc_id, sections, title="Contrato DataCloud 2026 · versão revisada", source="upload", method="extração",
                     author="DataCloud Tecnologia Ltda.", type="Contrato", date=DATE, start=DATE, end=None,
                     status="em revisão", version=2, authority=2,
                     metadata={"previous": doc["id"], "classification": "fixture"})
            new = save_version(s, id, doc_id, 2, {**current["fields"], "penalty": 12, "annex": True, "incident": 24},
                               method="extração")
            s.audit("Contrato atualizado", id, data.actor, f"{current['id']} → {new}")
            return review(s, {**c, "current": new, "document": doc_id, "ready": False}, data.actor)

    @app.get("/api/contracts/{id}/findings", tags=["Contratos"])
    def findings(id: str):
        with session() as s:
            c = get(s, "contracts", id)
            return [f for f in s.all("findings") if f["run"] == c.get("review")]

    @app.get("/api/reviews/{id}", tags=["Contratos"])
    def review_details(id: str):
        with session() as s:
            return {**get(s, "reviews", id), "findings": [f for f in s.all("findings") if f["run"] == id]}

    @app.get("/api/findings/{id}/evidence", tags=["Contratos"])
    def finding_evidence(id: str):
        with session() as s:
            return get(s, "findings", id)["evidences"]

    @app.post("/api/findings/{id}/explain", tags=["Contratos"])
    def explain_finding(id: str):
        key = api_key()
        if not key:
            raise HTTPException(503, "Configure NEURALAKE_API_KEY para gerar a explicação.")
        with session() as s:
            finding = get(s, "findings", id)
            contract = get(s, "contracts", finding["contract"])
            if finding["run"] != contract.get("review"):
                raise HTTPException(409, "A revisão mudou. Selecione uma verificação atual.")
            version = get(s, "contract_versions", finding["version"])
            exceptions = {e["document"]: e for e in s.all("exceptions")}
            approvals = {a["document"] for a in s.all("approvals") if a["version"] == version["id"]}
            documents, authorizations = {}, {}
            for evidence in finding["evidences"]:
                doc_id, section = evidence["document"], evidence["section"]
                doc = get(s, "documents", doc_id)
                exception = exceptions.get(doc_id)
                excerpt = evidence["excerpt"]
                if exception:
                    fields = ("contract", "limit", "scope", "date", "end", "reusable", "status")
                    applies = valid(s, exception, contract)
                    actual = finding["actual"]
                    authorizations[doc_id] = {**{field: exception[field] for field in fields},
                                              "valid_for_contract": applies,
                                              "covers_clause_value": applies and actual is not None and actual <= exception["limit"]}
                    if doc["metadata"].get("simulated") and section == "Autorização":
                        excerpt = json.dumps(authorizations[doc_id], ensure_ascii=False)
                elif not (doc["metadata"].get("classification") == "fixture"
                          or doc_id in approvals or doc_id == version["document"] == "DOC-010-R2"):
                    continue
                status = "versão contratual atual" if doc_id == version["document"] else doc["status"]
                entry = documents.setdefault(doc_id, {"id": doc_id, "title": doc["title"],
                                                      "status": status, "content": ""})
                entry["content"] += f"{section}\n{excerpt}\n\n"
            facts = {field: finding[field] for field in ("contract", "version", "rule", "status", "field", "actual", "expected")}
            facts["authorizations"] = authorizations
        result = synthesize(f"Explique o resultado da verificação {finding['name']} nesta revisão.",
                            DATE, list(documents.values()), key, facts=facts)
        if result["status"] != "generated":
            raise HTTPException(502, "O NeuraLake não retornou uma explicação com fontes verificáveis.")
        return {**result, "documents": [{"id": doc_id, "title": documents[doc_id]["title"]}
                                        for doc_id in result["sources"]]}

    @app.get("/api/ontology", tags=["Conhecimento"])
    def ontology():
        return {"types": TYPES, "relationships": RELATIONS}

    @app.get("/api/graph", tags=["Conhecimento"])
    def get_graph(root: str | None = None, depth: int = Query(1, ge=0, le=6), relation: str | None = None,
                  current: bool = False, target: str | None = None):
        with session() as s:
            return graph(s, root, depth, relation, current, target)

    @app.get("/api/graph/entities/{id}", tags=["Conhecimento"])
    def entity(id: str):
        with session() as s:
            return graph_entity(s, get(s, "entities", id))

    @app.get("/api/graph/entities/{id}/neighbors", tags=["Conhecimento"])
    def neighbors(id: str, depth: int = Query(1, ge=1, le=6), relation: str | None = None, current: bool = False):
        return get_graph(id, depth, relation, current)

    @app.get("/api/policies", tags=["Políticas"])
    def policies():
        with session() as s:
            return [{**p, "documents": [get(s, "documents", id) for id in p["versions"]]} for p in s.all("policies")]

    @app.get("/api/policies/{id}", tags=["Políticas"])
    def policy(id: str):
        with session() as s:
            return get(s, "policy_versions", id)

    @app.get("/api/rules", tags=["Políticas"])
    def rules():
        with session() as s:
            return live_rules(s)

    @app.post("/api/policies/{id}/publish", tags=["Políticas"])
    def publish(id: str, data: Actor):
        authorize(data.actor, ("ricardo",))
        with session(True) as s:
            p = get(s, "policy_versions", id)
            if id != "DOC-003" or p["status"] != "minuta":
                raise HTTPException(409, "A versão não está disponível para publicação.")
            result = impact(s)
            for doc_id, updates in [(id, dict(status="vigente", start=DATE)),
                                   ("DOC-002", dict(status="substituída", end="2026-12-04"))]:
                for table in ("policy_versions", "documents"):
                    s.put(table, **{**get(s, table, doc_id), **updates})
            s.edge("POL-DOC-003", "POL-DOC-002", "POLICY_SUPERSEDES", id, start=DATE, method="decisão humana")
            s.audit("Política publicada", id, data.actor, "Limite padrão atualizado de 10% para 8%.")
            for row in result["rows"]:
                c = get(s, "contracts", row["contract"])
                if row["affected"] and (c["status"] == "assinado" or row["exception"]):
                    s.put("impact_tasks", c["id"], **row, policy=id, state="avaliação humana pendente")
                if c["status"] == "em revisão":
                    review(s, c, data.actor)
            return result

    @app.get("/api/exceptions", tags=["Decisões"])
    def exceptions():
        with session() as s:
            return s.all("exceptions")

    @app.post("/api/exceptions", tags=["Decisões"])
    def exception(data: ExceptionRequest):
        authorize(data.actor, ("ricardo",))
        with session(True) as s:
            c = get(s, "contracts", data.contract)
            require_review(c)
            id = "EXC-" + uuid4().hex[:12]
            doc_id = "DOC-" + id
            text = f"Ricardo Almeida autoriza multa de até {data.limit:g}% para {data.contract}. {data.justification}"
            scope = "Reutilização expressa para o mesmo fornecedor." if data.reusable else f"Exclusivo para {data.contract}."
            s.ingest(doc_id, {"Autorização": text, "Escopo": scope}, title="Autorização de exceção",
                     source="out", type="Aprovação", author=ROLES[data.actor][0], date=DATE,
                     start=DATE, end=data.end.isoformat() if data.end else None, status="aprovada",
                     version=1, authority=3, metadata={"simulated": True}, method="decisão humana")
            s.audit("Exceção solicitada", data.contract, data.actor, data.justification)
            result = save_exception(s, id, data.contract, doc_id, data.limit, DATE, data.justification,
                                    data.end.isoformat() if data.end else None, data.reusable, "decisão humana")
            decision(s, c, data.actor, "Exceção aprovada", doc_id, [id, "RULE-001"])
            s.audit("Exceção aprovada", data.contract, data.actor, id)
            return {**result, "review": review(s, c, data.actor)}

    @app.post("/api/approvals", tags=["Decisões"])
    def approval(data: ApprovalRequest):
        actors = {"finance": "andre", "privacy": "beatriz", "security": "camila"}
        authorize(data.actor, (actors[data.field],))
        with session(True) as s:
            c = get(s, "contracts", data.contract)
            require_review(c)
            id = f"APR-{c['current']}-{data.field}"
            if s.get("approvals", id):
                raise HTTPException(409, "A aprovação desta versão já foi registrada.")
            finding = next((f for f in evaluate(s, c) if f["field"] == data.field), None)
            if not finding or finding["status"] != PENDING:
                raise HTTPException(409, "A aprovação deve corresponder a uma pendência da versão atual.")
            doc = "DOC-" + id
            name, department = ROLES[data.actor]
            s.ingest(doc, {"Aprovação": f"{name} registrou aprovação de {department} para {c['current']}."},
                     title="Aprovação · " + department, source="out", type="Aprovação", author=name,
                     date=DATE, start=DATE, end=None, status="aprovada", version=1, authority=3,
                     metadata={"simulated": True}, method="decisão humana")
            s.put("approvals", id, contract=c["id"], version=c["current"], field=data.field,
                  actor=data.actor, date=DATE, document=doc)
            s.node(id, "Approval", "Aprovação · " + department, document=doc)
            s.edge(id, c["id"], "APPROVAL_APPLIES_TO", doc, method="decisão humana")
            s.edge(id, data.actor, "APPROVAL_RECORDED_BY", doc, method="decisão humana")
            decision(s, c, data.actor, "Aprovação · " + department, doc, [id])
            s.audit("Aprovação registrada", c["id"], data.actor, department)
            return review(s, c, data.actor)

    @app.get("/api/decisions", tags=["Decisões"])
    def decisions():
        with session() as s:
            return s.all("decisions")

    @app.get("/api/approvals", tags=["Decisões"])
    def approvals():
        with session() as s:
            return s.all("approvals")

    def context_contract(s, data):
        query = normalize(data.task)
        match = next((c["id"] for c in s.all("contracts") if c["id"].lower() in query), None)
        return get(s, "contracts", data.contract or match or MAIN)["id"]

    @app.post("/api/context/retrieve", tags=["Contexto"])
    def context(data: ContextRequest):
        with session() as s:
            return retrieve(s, data.task, context_contract(s, data))

    def prepare_query(data):
        task = data.task.strip()
        if not task:
            raise HTTPException(422, "Informe uma pergunta.")
        key = api_key()
        if not key:
            raise HTTPException(503, "Configure NEURALAKE_API_KEY para usar as consultas contextuais.")
        with session() as s:
            contract = context_contract(s, data)
            documents = generation_documents(s, task, contract)
            network = graph(s, contract, 3)
        nodes = {node["id"]: node["label"] for node in network["nodes"]}
        edges = {edge["id"]: edge for edge in network["edges"]}
        sources = []
        for doc in documents:
            path = network["paths"].get(doc["id"], [])
            point = contract
            steps = []
            for id in path:
                edge = edges[id]
                forward = point == edge["source"]
                point = edge["target"] if forward else edge["source"]
                steps.append({"type": edge["type"], "reverse": not forward,
                              "id": point, "label": nodes[point]})
            sources.append({"id": doc["id"], "title": doc["title"], "status": doc["status"],
                            "path": path, "steps": steps, "selection_reasons": doc["selection_reasons"]})
        return task, key, contract, documents, sources, nodes.get(contract, contract)

    def generate_query(task, key, contract, documents, sources):
        result = synthesize(task, DATE, documents, key)
        if result["status"] == "no_sources":
            raise HTTPException(422, "O acervo não contém fontes para esta consulta.")
        if result["status"] == "unsupported":
            raise HTTPException(502, "O NeuraLake não retornou uma resposta com citações verificáveis. Tente novamente.")
        if result["status"] != "generated":
            raise HTTPException(502, "Não foi possível gerar a resposta com o NeuraLake. Tente novamente.")
        cited = set(result["sources"])
        return {**result, "contract": contract,
                "documents": [doc for doc in sources if doc["id"] in cited]}

    @app.post("/api/context/query", tags=["Contexto"])
    def query_context(data: ContextRequest):
        return generate_query(*prepare_query(data)[:5])

    @app.post("/api/context/query/stream", tags=["Contexto"])
    def stream_query(data: ContextRequest):
        task, key, contract, documents, sources, label = prepare_query(data)

        def events():
            yield json.dumps({"type": "context", "label": label, "documents": sources,
                              "payload": context_payload(task, DATE, documents)}) + "\n"
            try:
                answer = generate_query(task, key, contract, documents, sources)
                yield json.dumps({"type": "answer", "answer": answer}) + "\n"
            except HTTPException as error:
                yield json.dumps({"type": "error", "message": error.detail}) + "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/impact/analyze", tags=["Políticas"])
    @app.post("/api/impact/preview", tags=["Políticas"])
    def preview(data: Actor):
        authorize(data.actor, ROLES)
        with session(True) as s:
            result = impact(s)
            s.audit("Análise de impacto executada", "DOC-003", data.actor, f"{result['affected']} impactos potenciais")
            return {**result, "tasks": s.all("impact_tasks")}

    @app.get("/api/audit", tags=["Simulação"])
    def audit(entity: str = "", actor: str = "", type: str = "", contract: str = ""):
        with session() as s:
            return [e for e in reversed(s.all("audit_events")) if
                    (not entity or entity.casefold() in e["entity"].casefold()) and
                    (not contract or contract.casefold() in e["entity"].casefold()) and
                    (not actor or actor.casefold() in e["actor"].casefold()) and
                    (not type or normalize(type) in normalize(e["type"]))]

    @app.post("/api/evaluation/run", tags=["Contexto"])
    def evaluation(data: EvaluationRequest):
        with session(True) as s:
            result = benchmark(s, data.k)
            return s.put("evaluations", "latest", **result)

    @app.get("/api/evaluation/results", tags=["Contexto"])
    def evaluation_results():
        with session() as s:
            return s.get("evaluations", "latest")

    return app


class Reset(BaseModel):
    confirm: bool


class Actor(BaseModel):
    actor: str = Field(default="mariana", max_length=20)


class ExceptionRequest(Actor):
    contract: str = Field(max_length=40)
    limit: float = Field(gt=0, le=100)
    justification: str = Field(min_length=10, max_length=1500)
    end: date | None = None
    reusable: bool = False

    @model_validator(mode="after")
    def check_end(self):
        if self.end and self.end < date.fromisoformat(DATE):
            raise ValueError("Validade anterior à data da simulação.")
        if len(self.justification.strip()) < 10:
            raise ValueError("Informe a justificativa da exceção.")
        return self


class ApprovalRequest(Actor):
    contract: str = Field(max_length=40)
    field: str = Field(pattern=r"^(finance|privacy|security)$")


class ContextRequest(BaseModel):
    task: str = Field(default="", max_length=1500)
    contract: str | None = Field(default=None, max_length=40)


class EvaluationRequest(BaseModel):
    k: int = Field(default=5, ge=1, le=20)


app = create_app()

