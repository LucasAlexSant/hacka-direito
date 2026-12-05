from contextlib import asynccontextmanager, contextmanager
from datetime import date, timedelta
import csv
import io
import json
import logging
import re
import threading
import time
from pathlib import PureWindowsPath
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from . import auth, contracts as contractlib, datajud, exports, extraction, governance, jobs as jobslib, llm, notify
from . import prazos, consistency, permissions
from . import processes as cases
from .config import ROOT, setting
from .corpus import PREFIX, Corpus
from .context import DISCOVERY_QUESTION, QUESTIONS, benchmark, generation_documents, graph, normalize, retrieve, search
from .generation import context_payload, synthesize
from .legal import basis, contract_legal, legal_sources, link_basis, process_sources, warm
from .rules import PENDING, active, describe, evaluate, impact, live_rules, review, rule_of, valid
from .seed import demo_revision, save_exception, seed, suggestion
from .store import MAIN, RELATIONS, ROLES, TYPES, Store, create_indexes, engine, metadata, today
from .extraction import PATTERNS, sentence_at

logger = logging.getLogger("lexgraph")
APPROVERS = {"finance": "andre", "privacy": "beatriz", "security": "camila"}
APPROVAL_LABELS = {"finance": "Financeiro", "privacy": "Privacidade", "security": "Segurança"}


def create_app(db=engine, corpus=None):
    corpus = corpus if corpus is not None else Corpus.default()

    @contextmanager
    def session(write=False):
        with db.begin() as conn:
            if write:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            yield Store(conn, corpus)

    @asynccontextmanager
    async def lifespan(_):
        metadata.create_all(db)
        with db.begin() as conn:
            create_indexes(conn)
        with session(True) as s:
            if not s.get("simulation_state", "state"):
                seed(s)
            elif s.corpus:
                link_basis(s)  # bancos criados antes da base legal das regras
        if corpus.available:
            threading.Thread(target=warm, args=(corpus,), daemon=True).start()
        yield
        corpus.close()

    app = FastAPI(title="LexGraph", version="1.1.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    jobs = jobslib.Jobs(session)

    @app.middleware("http")
    async def access_log(request: Request, call_next):
        """Uma linha JSON por requisição, com identificador para correlacionar com os registros de envio."""
        request_id = request.headers.get("x-request-id") or uuid4().hex[:12]
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith("/api"):
            logger.info(json.dumps({"id": request_id, "method": request.method, "path": request.url.path,
                                    "status": response.status_code,
                                    "ms": round((time.perf_counter() - started) * 1000, 1)}))
        return response

    # Entrada e saúde não exigem sessão. Todas as outras rotas de /api exigem um token válido; as permissões
    # de cada operação são conferidas na própria rota.
    PUBLIC_API = {"/api/health", "/api/auth/login", "/api/auth/profiles"}

    @app.middleware("http")
    async def require_session(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api") and path not in PUBLIC_API and request.method != "OPTIONS":
            try:
                auth.current_actor(request)
            except HTTPException as error:
                return JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)
        return await call_next(request)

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

    def require_review(contract):
        contractlib.require_review(contract)

    def decision(s, contract, actor, title, document, basis_ids):
        id = "DEC-" + uuid4().hex[:12]
        record = s.put("decisions", id, contract=contract["id"], version=contract["current"],
                       actor=actor, date=today(), title=title, document=document)
        s.node(id, "Decision", title, document=document)
        for target in [contract["id"], actor, *basis_ids]:
            s.edge(id, target, "DECISION_BASED_ON", document, method="decisão humana")
        s.edge(document, id, "DOCUMENT_SUPPORTS", document, method="decisão humana")
        return record

    def announce(s, *texts):
        for text in texts:
            notify.enqueue(s, text)

    def deliver():
        """Envia as notificações gravadas, depois do commit."""
        notify.dispatch(session)

    def record_calls(actor, *results):
        """Grava a telemetria e os envios das chamadas de IA feitas pela operação."""
        with session(True) as s:
            for result in results:
                if isinstance(result, dict) and result.get("telemetry"):
                    governance.record(s, actor, result["telemetry"])

    def ai_ready():
        if not llm.available():
            raise HTTPException(503, "Configure NEURALAKE_API_KEY e aprove o provedor em "
                                     "LEXGRAPH_APPROVED_PROVIDERS para gerar respostas com IA.")

    def process_names(s):
        """Nomes de pessoas físicas das partes de todos os processos: saem mascarados em qualquer envio."""
        return [name for p in s.all("processes") for name in governance.personal_names(p.get("parties"))]

    # ---------------------------------------------------------------- sessão e simulação

    @app.post("/api/auth/login", tags=["Sessão"])
    def login(data: Login):
        """Emite o token de um perfil simulado. Desativado com LEXGRAPH_DEMO_LOGIN=0."""
        if not auth.demo_login_enabled():
            raise HTTPException(404, "Login de demonstração desativado. Use o provedor de identidade.")
        if data.profile not in ROLES:
            raise HTTPException(404, "Perfil simulado desconhecido.")
        return {"token": auth.issue(data.profile), "actor": data.profile, "name": ROLES[data.profile][0],
                "department": ROLES[data.profile][1], "permissions": sorted(permissions.permissions(data.profile))}

    @app.get("/api/auth/profiles", tags=["Sessão"])
    def profiles():
        if not auth.demo_login_enabled():
            return []
        return [{"id": id, "name": name, "department": department} for id, (name, department) in ROLES.items()]

    @app.get("/api/auth/me", tags=["Sessão"])
    def me(actor: auth.Actor):
        name, department = ROLES[actor]
        return {"actor": actor, "name": name, "department": department,
                "permissions": sorted(permissions.permissions(actor))}

    @app.get("/api/health", tags=["Simulação"])
    def health():
        with session() as s:
            get(s, "simulation_state", "state")
        return {"status": "ok"}

    @app.get("/api/demo/state", tags=["Simulação"])
    def state():
        return {"date": today(), "roles": ROLES, "main": MAIN, "questions": QUESTIONS,
                "synthetic": True, "discovery_question": DISCOVERY_QUESTION}

    @app.post("/api/demo/reset", tags=["Simulação"])
    def reset(data: Reset, actor: auth.Actor):
        permissions.require(actor, "demo:reset")
        if not data.confirm:
            raise HTTPException(400, "Confirme a restauração do cenário.")
        with session(True) as s:
            s.clear()
            seed(s)
            s.audit("Cenário restaurado", "simulation_state", actor, today())
        return state()

    @app.get("/api/governance/providers", tags=["Governança"])
    def providers():
        """Provedores de IA e de dados: aprovação e configuração. Não expõe chaves."""
        return {"approved": sorted(p.strip() for p in setting("LEXGRAPH_APPROVED_PROVIDERS").split(",") if p.strip()),
                "providers": [{"id": p.name, "label": governance.PROVIDER_LABELS.get(p.name, p.name),
                               "approved": governance.approved(p.name), "configured": p.configured()}
                              for p in llm.PROVIDERS.values()] +
                             [{"id": pid, "label": label, "approved": governance.approved(pid),
                               "configured": pid != "webhook" or notify.enabled()}
                              for pid, label in (("typesafe", "TypeSafe (Jev)"), ("datajud", "DataJud"),
                                                 ("webhook", "Webhook de notificações"))]}

    @app.get("/api/governance/transmissions", tags=["Governança"])
    def transmissions(limit: int = Query(100, ge=1, le=1000)):
        """Envios a provedores externos, do mais recente para o mais antigo."""
        with session() as s:
            return list(reversed(s.all("transmissions")))[:limit]

    @app.get("/api/governance/llm-calls", tags=["Governança"])
    def llm_calls(limit: int = Query(100, ge=1, le=1000)):
        with session() as s:
            return list(reversed(s.all("llm_calls")))[:limit]

    @app.get("/api/dashboard", tags=["Simulação"])
    def dashboard():
        with session() as s:
            counts = {t: len(s.all(t)) for t in ("documents", "sources", "entities", "relationships", "exceptions")}
            contracts = s.all("contracts")
            return {**counts, "contracts": sum(c["status"] != "encerrado" for c in contracts),
                    "policies": len(active(s)), "pending": sum(c["status"] == "em revisão" and not c.get("ready")
                                                              for c in contracts),
                    "activity": s.all("audit_events")[-6:][::-1], "date": today()}

    # ---------------------------------------------------------------- conhecimento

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
            return [{**d, "entities": [e["target"] for e in links if e["source"] == d["id"]]}
                    for d in rows if all(not value or d[key] == value
                    for key, value in (("source", source), ("status", status), ("type", type)))]

    @app.post("/api/documents/upload", tags=["Conhecimento"])
    async def upload(actor: auth.Actor, file: UploadFile = File(...)):
        permissions.require(actor, "document:write")
        name = PureWindowsPath(file.filename or "").name
        ext = PureWindowsPath(name).suffix.lower()
        if ext not in (".txt", ".md", ".json"):
            raise HTTPException(415, "Envie TXT, Markdown ou JSON.")
        payload = await file.read(1024 * 1024 + 1)
        if len(payload) > 1024 * 1024:
            raise HTTPException(413, "O limite é 1 MiB.")
        try:
            content = payload.decode("utf-8-sig")
            if ext == ".json":
                json.loads(content)
        except ValueError as exc:
            raise HTTPException(422, "Conteúdo inválido. Use UTF-8 e JSON válido.") from exc
        if not content.strip():
            raise HTTPException(422, "O documento está vazio.")
        sections = {}
        title, lines = "Texto original", []
        for line in content.splitlines():
            heading = re.match(r"^#{1,6}\s+(.+)", line) if ext == ".md" else None
            if heading:
                if lines:
                    sections[f"{len(sections)+1} · {title}"] = "\n".join(lines)
                title, lines = heading[1], []
            else:
                lines.append(line)
        if lines:
            sections[f"{len(sections)+1} · {title}"] = "\n".join(lines)
        if not sections:
            sections["Texto original"] = content
        with session(True) as s:
            result = s.ingest("UP-" + uuid4().hex[:12], sections, content=content, method="extração",
                              title=name[:255], source="upload", type="Desconhecido", author="Desconhecido",
                              date=today(), start=None, end=None, status="classificação pendente", version=1,
                              authority=0, metadata={"format": ext, "bytes": len(payload)})
            links = [e for e in s.all("relationships") if e["source"] == result["id"]]
            return {**result, "ingestion": {"format": ext, "bytes": len(payload), "sections": len(sections),
                                            "linked_entities": len(links), "indexed": True, "audited": True}}

    @app.get("/api/documents/{id}", tags=["Conhecimento"])
    def document(id: str):
        if id.startswith(PREFIX):
            item = corpus.document(id)
            if not item:
                raise HTTPException(404, f"Norma indisponível no acervo: {id}")
            with session() as s:
                item["relationships"] = [e for e in s.all("relationships") if e["target"] == id]
            return item
        with session() as s:
            item = get(s, "documents", id)
            return {**item, "relationships": [e for e in s.all("relationships") if e["document"] == id],
                    "history": [a for a in s.all("audit_events") if a["entity"] == id]}

    @app.delete("/api/documents/{id}", tags=["Conhecimento"])
    def remove_document(id: str, actor: auth.Actor):
        """Remove do acervo um documento importado. Se for peça de processo, remove também o processo."""
        permissions.require(actor, "document:delete")
        with session(True) as s:
            doc = get(s, "documents", id)
            process = (doc.get("metadata") or {}).get("process")
            if not (id.startswith("UP-") or process):
                raise HTTPException(409, "Só documentos importados ou peças de processo podem ser removidos.")
            if s.referenced(id):
                raise HTTPException(409, "Documento citado em decisão, exceção, aprovação ou versão contratual. Não pode ser removido.")
            record = s.get("processes", process) if process else None
            if record:
                cases.detach(s, record, actor)
            else:
                s.drop_document(id)
                s.audit("Documento removido", id, actor, doc["title"])
            return {"id": id, "removed": True}

    # ---------------------------------------------------------------- contratos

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
    def run_review(id: str, actor: auth.Actor):
        permissions.require(actor, "contract:review")
        with session(True) as s:
            result = review(s, get(s, "contracts", id), actor)
            if result["ready"]:
                announce(s, f"Revisão de {id} apta para encaminhamento à formalização.")
        deliver()
        return result

    @app.post("/api/contracts/{id}/extractions", tags=["Contratos"])
    def extract_contract(id: str, data: ExtractionRequest, actor: auth.Actor):
        """Propõe os campos da nova versão a partir de um documento importado. Nada entra no motor antes da
        confirmação em `POST /api/contracts/{id}/versions`."""
        permissions.require(actor, "contract:revise")
        with session() as s:
            c = get(s, "contracts", id)
            require_review(c)
            doc = get(s, "documents", data.document)
            sections = doc["sections"]
            names = process_names(s)
        proposal = extraction.extract(sections, names=names, log=(log := []))
        record_calls(actor, {"telemetry": log[-1]} if log else None)
        with session(True) as s:
            ext_id = "EXT-" + uuid4().hex[:12]
            record = s.put("extractions", ext_id, contract=id, document=data.document, actor=actor, date=today(),
                           status="aguardando confirmação", **proposal)
            s.audit("Campos propostos", id, actor, f"{ext_id} · fonte {proposal['source']}")
        return record

    @app.get("/api/extractions/{id}", tags=["Contratos"])
    def get_extraction(id: str):
        with session() as s:
            return get(s, "extractions", id)

    @app.post("/api/contracts/{id}/versions", tags=["Contratos"])
    def revise(id: str, data: VersionRequest, actor: auth.Actor):
        """Registra a nova versão com os campos confirmados pela pessoa e roda a revisão."""
        permissions.require(actor, "contract:revise")
        with session(True) as s:
            c = get(s, "contracts", id)
            require_review(c)
            ext = get(s, "extractions", data.extraction)
            if ext["contract"] != id or ext["status"] != "aguardando confirmação":
                raise HTTPException(409, "A extração não está pendente de confirmação para este contrato.")
            try:
                fields = extraction.confirmed(data.fields)
            except extraction.ProposalError as error:
                raise HTTPException(422, f"Campo inválido: {error}") from error
            # Cada campo confirmado sem alteração aponta para a seção de onde saiu o trecho da proposta.
            proposed = {f["field"]: f for f in ext["fields"]}
            sources = {name: proposed[name]["section"] for name, value in fields.items()
                       if proposed.get(name, {}).get("section") and proposed[name]["value"] == value}
            result = contractlib.apply_version(s, c, ext["document"], fields, actor, sources=sources)
            s.put("extractions", data.extraction, **{**{k: v for k, v in ext.items() if k != "id"},
                                                     "status": "confirmada", "confirmed_by": actor,
                                                     "fields": fields})
            if result["ready"]:
                announce(s, f"Revisão de {id} apta para encaminhamento à formalização.")
        deliver()
        return result

    @app.post("/api/contracts/{id}/versions/demo", tags=["Contratos"])
    def revise_demo(id: str, actor: auth.Actor):
        """Versão revisada do cenário de demonstração (CTR-2026-042). Só pode ser recebida uma vez."""
        permissions.require(actor, "contract:revise")
        with session(True) as s:
            c = get(s, "contracts", id)
            require_review(c)
            current = get(s, "contract_versions", c["current"])
            if id != MAIN or current["number"] != 1:
                raise HTTPException(409, "A versão revisada de demonstração só pode ser recebida uma vez.")
            doc = get(s, "documents", current["document"])
            doc_id, sections, fields = demo_revision(doc)
            s.ingest(doc_id, sections, title="Contrato DataCloud 2026 · versão revisada", source="upload", method="extração",
                     author="DataCloud Tecnologia Ltda.", type="Contrato", date=today(), start=today(), end=None,
                     status="em revisão", version=2, authority=2,
                     metadata={"previous": doc["id"], "classification": "fixture"})
            result = contractlib.apply_version(s, c, doc_id, fields, actor)
            announce(s, f"Versão revisada de {id} recebida; a revisão foi refeita.")
        deliver()
        return result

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
    def explain_finding(id: str, actor: auth.Actor):
        ai_ready()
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
            legal = []
            for i, item in enumerate((i for i in basis(s.corpus).get(finding["field"], []) if i["text"]), 1):
                legal_id = f"LEX-{i}"
                documents[legal_id] = {"id": legal_id, "title": f"{item['short']} · {item['article']}",
                                       "status": "fundamento legal · acervo normativo", "content": item["text"],
                                       "ref": {"id": item["norm"], "section": item["article"]}}
                legal.append({"source": legal_id, "norm": item["label"], "article": item["article"],
                              "summary": item["summary"]})
            if legal:
                facts["legal_basis"] = legal
            names = process_names(s)
        result = synthesize(f"Explique o resultado da verificação {finding['name']} nesta revisão.",
                            today(), list(documents.values()), facts=facts, names=names,
                            purpose="explicação de verificação")
        record_calls(actor, result)
        if result["status"] != "generated":
            raise HTTPException(502, "O NeuraLake não retornou uma explicação com fontes verificáveis.")
        return {**result, "documents": [{"id": doc_id, "title": documents[doc_id]["title"],
                                         **({"ref": documents[doc_id]["ref"]} if "ref" in documents[doc_id] else {})}
                                        for doc_id in result["sources"]]}

    @app.get("/api/contracts/{id}/legal", tags=["Contratos"])
    def contract_basis(id: str):
        """Base legal de cada regra (dispositivos do acervo) e alertas jurídicos: litígios com o fornecedor
        e normas revogadas citadas no contrato."""
        with session() as s:
            return contract_legal(s, get(s, "contracts", id))

    @app.get("/api/contracts/{id}/opinion.docx", tags=["Contratos"])
    def opinion_docx(id: str):
        """Parecer em DOCX com as verificações, as evidências e as fontes citadas."""
        with session() as s:
            c = get(s, "contracts", id)
            current = [f for f in s.all("findings") if f["run"] == c.get("review")]
            sources_list = sorted({e["document"] for f in current for e in f["evidences"]})
            sources_docs = [{"id": d, "title": get(s, "documents", d)["title"], "status": get(s, "documents", d)["status"]}
                            for d in sources_list]
        body = exports.opinion(f"Parecer · {id}", c, current, sources_docs, today())
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="parecer-{id}.docx"'})

    @app.get("/api/contracts/{id}/redline.docx", tags=["Contratos"])
    def redline_docx(id: str, rule: str = Query("RULE-001", max_length=40)):
        """Redline da cláusula da regra: a frase que descumpre a política marcada como retirada e a sugestão em
        destaque."""
        with session() as s:
            c = get(s, "contracts", id)
            finding = next((f for f in s.all("findings") if f["run"] == c.get("review") and f["rule"] == rule), None)
            if not finding or not finding.get("suggestion"):
                raise HTTPException(409, "Não há sugestão de cláusula para esta verificação.")
            version = get(s, "contract_versions", c["current"])
            section = next((e["section"] for e in finding["evidences"] if e["document"] == version["document"]), None)
            clause = get(s, "clauses", f"{version['id']}:{section}") if section else None
            if not clause:
                raise HTTPException(409, "A cláusula da verificação não está registrada nesta versão.")
        original = clause["text"]
        match = PATTERNS["penalty"].search(original) if rule == "RULE-001" else None
        if match:
            target = sentence_at(original, match.start(), match.end())
            suggested = original.replace(target, finding["suggestion"]) if target in original else finding["suggestion"]
        else:
            suggested = finding["suggestion"]
        body = exports.redline(f"Redline · {id} · {finding['name']}", section, original, suggested)
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="redline-{id}.docx"'})

    # ---------------------------------------------------------------- processos

    def process_detail(s, record):
        return {**record, "similar": cases.similar(s, record),
                "contract_status": {id: (c := s.get("contracts", id)) and {"status": c["status"],
                                                                           "supplier": c["supplier"]}
                                    for id in record["contracts"]}}

    @app.get("/api/processes", tags=["Processos"])
    def list_processes():
        with session() as s:
            return [cases.summary(p) for p in sorted(s.all("processes"), key=lambda p: p["date"], reverse=True)]

    @app.post("/api/processes", tags=["Processos"])
    async def attach_process(actor: auth.Actor, file: UploadFile = File(...)):
        """Anexa uma peça processual (PDF com texto, TXT, Markdown ou JSON do DataJud)."""
        permissions.require(actor, "process:write")
        name = PureWindowsPath(file.filename or "").name
        payload = await file.read(cases.MAX_BYTES + 1)
        if len(payload) > cases.MAX_BYTES:
            raise HTTPException(413, "O limite é 15 MiB.")
        try:
            text, pages = cases.read(name, payload)
        except cases.UploadError as error:
            raise HTTPException(error.status, error.message) from error
        with session(True) as s:
            record = cases.attach(s, name, text, PureWindowsPath(name).suffix.lower(), len(payload), pages, actor)
            return process_detail(s, record)

    @app.post("/api/processes/sample", tags=["Processos"])
    def attach_sample(actor: auth.Actor):
        """Anexa a contestação sintética da demonstração (Nexora × DataCloud)."""
        permissions.require(actor, "process:write")
        file = ROOT / "data/fixtures/processo-exemplo.md"
        with session(True) as s:
            record = cases.attach(s, file.name, file.read_text(encoding="utf-8"), ".md", file.stat().st_size,
                                  actor=actor, synthetic=True)
            return process_detail(s, record)

    @app.get("/api/processes/{id}", tags=["Processos"])
    def process(id: str):
        with session() as s:
            return process_detail(s, get(s, "processes", id))

    @app.delete("/api/processes/{id}", tags=["Processos"])
    def remove_process(id: str, actor: auth.Actor):
        """Remove o processo, a peça anexada e as relações dos dois no grafo. As normas do acervo são mantidas."""
        permissions.require(actor, "process:delete")
        with session(True) as s:
            record = get(s, "processes", id)
            if s.referenced(record["document"]):
                raise HTTPException(409, "Documento citado em decisão, exceção, aprovação ou versão contratual. Não pode ser removido.")
            cases.detach(s, record, actor)
            return {"id": id, "removed": True}

    @app.post("/api/processes/{id}/analyze", tags=["Processos"])
    def analyze_process(id: str, data: ProcessAnalysis, actor: auth.Actor):
        ai_ready()
        with session() as s:
            record = get(s, "processes", id)
            documents, facts = cases.analysis_sources(s, record, data.mode)
            title, task = cases.task(record, data.mode)
            names = governance.personal_names(record.get("parties"))
        result = synthesize(task, today(), documents, facts=facts, words=280, chars=12000, guidance=cases.GUIDANCE,
                            names=names, purpose=f"análise de processo · {data.mode}")
        record_calls(actor, result)
        if result["status"] != "generated":
            raise HTTPException(502, "O NeuraLake não retornou uma análise com fontes verificáveis. Tente novamente.")
        with session() as s:
            outside = cases.unverified(s, record, result["answer"], documents)
        keys = ("id", "title", "status", "ref", "origin", "steps")
        view = [{k: doc[k] for k in keys if k in doc} for doc in documents]
        cited = set(result["sources"])
        return {**result, "mode": data.mode, "title": title, "unverified": outside,
                "documents": [doc for doc in view if doc["id"] in cited],
                "legal": [doc for doc in view if doc["id"].startswith("LEX")]}

    @app.post("/api/processes/{id}/consistency", tags=["Processos"], status_code=202)
    def process_consistency(id: str, actor: auth.Actor):
        """Consistência dos argumentos, como tarefa em segundo plano. Consulte `GET /api/jobs/{id}`."""
        ai_ready()
        with session() as s:
            record = get(s, "processes", id)
            document = s.get("documents", record["document"])
            found = consistency.sources(s, record)
            names = governance.personal_names(record.get("parties"))
        key = jobslib.cache_key("consistencia", document["hash"], llm.PROMPT_VERSION, id)

        def work(report):
            report("extraindo argumentos das partes")
            log = []
            result = consistency.run(record, document, found, names=names, log=log)
            report("gravando o resultado")
            with session(True) as s:
                for telemetry in log:
                    governance.record(s, actor, telemetry)
                current = get(s, "processes", id)
                s.put("processes", id, **{**{k: v for k, v in current.items() if k != "id"}, "consistency": result})
            return result

        return jobs.submit("consistencia", key, actor, work)

    @app.post("/api/processes/{id}/datajud", tags=["Processos"])
    def sync_datajud(id: str, actor: auth.Actor):
        """Consulta o DataJud pelo número CNJ e registra movimentos novos como alerta."""
        permissions.require(actor, "process:write")
        reason = datajud.blocked()
        if reason:
            raise HTTPException(503, reason)
        with session() as s:
            record = get(s, "processes", id)
            if not record.get("number"):
                raise HTTPException(409, "O processo não tem número CNJ identificado.")
            court = record.get("court")
        try:
            body = datajud.fetch(record["number"], court, datajud.api_key())
        except datajud.DataJudError as error:
            raise HTTPException(502, str(error)) from error
        with session(True) as s:
            log = {"purpose": "monitor DataJud", "prompt_version": "datajud", "sha256": governance.digest([record["number"]]),
                   "bytes": len(record["number"]), "documents": [record["document"]], "masked": 0,
                   "attempts": [{"provider": "datajud", "status": "ok", "latency_ms": 0}], "provider": "datajud",
                   "model": "DataJud", "status": "ok", "latency_ms": 0}
            governance.record(s, actor, log)
            current = get(s, "processes", id)
            moves = datajud.movements(body)
            fresh = datajud.new_movements(current.get("movements", []), moves)
            alerts = [a for a in current.get("alerts", []) if a.get("kind") != "movimentação_nova"]
            if fresh:
                alerts.insert(0, {"level": "média", "kind": "movimentação_nova", "title": f"{len(fresh)} movimentação(ões) nova(s) no DataJud",
                                  "detail": "; ".join(f"{m['data'][:10]} {m['nome']}" for m in fresh[-5:])})
            s.put("processes", id, **{**{k: v for k, v in current.items() if k != "id"}, "movements": moves,
                                      "alerts": alerts,
                                      "datajud": {"checked": today(), "total": len(moves), "new": fresh}})
            s.audit("Movimentos consultados no DataJud", id, actor, f"{len(moves)} movimentos · {len(fresh)} novos")
            if fresh:
                announce(s, f"Processo {current.get('number')}: {len(fresh)} movimentação(ões) nova(s) no DataJud.")
            result = process_detail(s, s.get("processes", id))
        deliver()
        return result

    # ---------------------------------------------------------------- tarefas

    @app.get("/api/jobs/{id}", tags=["Tarefas"])
    def job(id: str):
        found = jobs.get(id)
        if not found:
            raise HTTPException(404, "Tarefa desconhecida.")
        return found

    @app.get("/api/jobs/{id}/events", tags=["Tarefas"])
    def job_events(id: str):
        if jobs.get(id) is None:
            raise HTTPException(404, "Tarefa desconhecida.")
        return StreamingResponse(jobs.events(id), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ---------------------------------------------------------------- grafo e acervo

    @app.get("/api/ontology", tags=["Conhecimento"])
    def ontology():
        return {"types": TYPES, "relationships": RELATIONS}

    @app.get("/api/graph", tags=["Conhecimento"])
    def get_graph(root: str | None = None, depth: int = Query(1, ge=0, le=6), relation: str | None = None,
                  current: bool = False, target: str | None = None, limit: int = Query(40, ge=1, le=200)):
        with session() as s:
            return graph(s, root, depth, relation, current, target, corpus=corpus, limit=limit)

    @app.get("/api/graph/search", tags=["Conhecimento"])
    def graph_search(q: str = Query(..., min_length=1), limit: int = Query(12, ge=1, le=50)):
        needle = normalize(q.strip())
        with session() as s:
            local = [n for n in s.all("entities") if needle in normalize(n["id"] + " " + n["label"])][:limit]
        seen = {n["id"] for n in local}
        found = [n for n in corpus.search(q, limit) if n["id"] not in seen] if corpus.available else []
        return (local + found)[:limit]

    @app.get("/api/graph/entities/{id}", tags=["Conhecimento"])
    def entity(id: str):
        with session() as s:
            item = s.get("entities", id) or corpus.get(id)
        if not item:
            raise HTTPException(404, f"Registro indisponível: {id}")
        return item

    @app.get("/api/graph/entities/{id}/neighbors", tags=["Conhecimento"])
    def neighbors(id: str, depth: int = Query(1, ge=1, le=6), relation: str | None = None, current: bool = False,
                  limit: int = Query(40, ge=1, le=200)):
        return get_graph(id, depth, relation, current, None, limit)

    @app.get("/api/corpus", tags=["Acervo normativo"])
    def corpus_stats():
        """Tamanho do acervo importado de ctresb/leis e modo de busca disponível."""
        return corpus.stats()

    @app.get("/api/corpus/search", tags=["Acervo normativo"])
    def corpus_search(q: str = Query(..., min_length=1), limit: int = Query(20, ge=1, le=100),
                      esfera: str | None = None):
        if not corpus.available:
            raise HTTPException(503, "Acervo normativo não importado. Rode python -m backend.app.corpus_build.")
        return corpus.search(q, limit, esfera)

    # ---------------------------------------------------------------- prazos

    @app.get("/api/prazos", tags=["Prazos"])
    def calculate_deadline(publicacao: date, prazo: int = Query(..., ge=1, le=365),
                           unidade: str = Query("dias úteis", max_length=20), tribunal: str | None = Query(None, max_length=20)):
        """Vencimento de um prazo processual (CPC arts. 219, 220 e 224), com feriados e recesso."""
        try:
            return prazos.deadline(publicacao, prazo, unidade, tribunal)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    # ---------------------------------------------------------------- políticas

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

    @app.post("/api/policies/{id}/drafts", tags=["Políticas"])
    def draft_policy(id: str, data: DraftIn, actor: auth.Actor):
        """Cria uma minuta de política com regras em formulário, sem código. Não altera a carteira: a
        simulação (`/simulate`) mostra o efeito antes da publicação."""
        permissions.require(actor, "policy:draft")
        for rule in data.rules:
            check_expected(rule)
        with session(True) as s:
            policy_record = get(s, "policies", id)
            number = len(policy_record.get("versions", [])) + 1
            doc_id = f"DOC-DRAFT-{uuid4().hex[:8]}"
            lines = [f"{r.name}: campo {r.field}, operador {r.operator}, requisito {describe(r.operator, r.expected)}."
                     for r in data.rules]
            s.ingest(doc_id, {"Regras": "\n".join(lines)}, title=f"{policy_record['name']} · {data.label}",
                     source="out", type="Política", author=ROLES[actor][0], date=today(), start=None, end=None,
                     status="minuta", version=number, authority=2, metadata={"classification": "draft"},
                     method="decisão humana")
            s.put("policy_versions", doc_id, policy=id, document=doc_id, version=number, status="minuta",
                  start=None, end=None)
            s.node("POL-" + doc_id, "PolicyVersion", f"{policy_record['name']} · {data.label}", document=doc_id)
            s.edge(id, "POL-" + doc_id, "POLICY_HAS_VERSION", doc_id)
            for rule in data.rules:
                key = rule.key or f"RULE-NEW-{uuid4().hex[:6]}"
                threshold = rule.threshold if rule.condition == "value" else None
                s.node(key, "Rule", rule.name)
                s.put("rules", f"{key}:{doc_id}", key=key, name=rule.name, field=rule.field, operator=rule.operator,
                      expected=rule.expected, condition=rule.condition, threshold=threshold, severity=rule.severity,
                      department=rule.department, document=doc_id, section=rule.section, clause=rule.clause,
                      exception=None, suggestion=rule.suggestion or suggestion(rule.field, rule.expected),
                      cap=rule.cap, authority=rule.authority, informal=rule.informal)
                s.edge("POL-" + doc_id, key, "POLICY_HAS_RULE", doc_id, rule.section)
            policy_record["versions"] = [*policy_record.get("versions", []), doc_id]
            s.put("policies", id, **{k: v for k, v in policy_record.items() if k != "id"})
            s.audit("Minuta criada", doc_id, actor, f"{len(data.rules)} regra(s)")
            return {"id": doc_id, "policy": id, "status": "minuta", "rules": len(data.rules)}

    @app.post("/api/policies/{id}/simulate", tags=["Políticas"])
    def simulate_policy(id: str, actor: auth.Actor):
        """Efeito da minuta sobre a carteira, contrato a contrato, sem publicar."""
        permissions.require(actor, "impact:run")
        with session(True) as s:
            get(s, "policy_versions", id)
            try:
                result = impact(s, id)
            except ValueError as error:
                raise HTTPException(409, str(error)) from error
            s.audit("Simulação de política", id, actor, f"{result['affected']} impactos potenciais")
            return {**result, "policy": id}

    @app.post("/api/policies/{id}/publish", tags=["Políticas"])
    def publish(id: str, actor: auth.Actor):
        permissions.require(actor, "policy:publish")
        with session(True) as s:
            p = get(s, "policy_versions", id)
            if p["status"] != "minuta":
                raise HTTPException(409, "A versão não está disponível para publicação.")
            previous = [v for v in s.all("policy_versions") if v["policy"] == p["policy"]
                        and v["status"] == "vigente" and v["document"] != id]
            result = impact(s, id) if previous else {"rows": [], "affected": 0, "changes": [], "old": None, "new": None}
            yesterday = (date.fromisoformat(today()) - timedelta(days=1)).isoformat()
            for old in previous:
                set_status(s, old["document"], status="substituída", end=yesterday)
                s.edge("POL-" + id, "POL-" + old["document"], "POLICY_SUPERSEDES", id, start=today(),
                       method="decisão humana")
            set_status(s, id, status="vigente", start=today())
            changes = "; ".join(f"{c['name']}: {c['old']} → {c['new']}" for c in result["changes"]) or "sem alteração de limite"
            s.audit("Política publicada", id, actor, changes)
            for row in result["rows"]:
                c = get(s, "contracts", row["contract"])
                if row["affected"] and (c["status"] == "assinado" or row["exception"]):
                    s.put("impact_tasks", f"{c['id']}:{row['rule']}", **row, policy=id, state="avaliação humana pendente")
                if c["status"] == "em revisão":
                    review(s, c, actor)
            announce(s, f"Política publicada ({id}): {result['affected']} contrato(s) com impacto potencial.")
        deliver()
        return result

    def set_status(s, doc_id, **updates):
        for table in ("policy_versions", "documents"):
            current = get(s, table, doc_id)
            s.put(table, doc_id, **{**{k: v for k, v in current.items() if k != "id"}, **updates})

    def check_expected(rule):
        op, value = rule.operator, rule.expected
        ok = {
            "max": isinstance(value, (int, float)) and not isinstance(value, bool),
            "min": isinstance(value, (int, float)) and not isinstance(value, bool),
            "eq": value is not None,
            "between": isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value)
                       and value[0] <= value[1],
            "in": isinstance(value, list) and len(value) > 0,
            "exists": True,
            "regex": isinstance(value, str) and _valid_regex(value),
            "date_max": isinstance(value, str) and _valid_date(value),
            "approval": isinstance(value, bool),
        }.get(op, False)
        if not ok:
            raise HTTPException(422, f"Requisito inválido para o operador {op} na regra {rule.name}.")

    @app.get("/api/exceptions", tags=["Decisões"])
    def exceptions():
        with session() as s:
            return s.all("exceptions")

    @app.post("/api/exceptions", tags=["Decisões"])
    def exception(data: ExceptionRequest, actor: auth.Actor):
        permissions.require(actor, "exception:grant")
        with session(True) as s:
            c = get(s, "contracts", data.contract)
            require_review(c)
            rule = rule_of(s, data.rule)
            if rule is None or rule.get("cap") is None:
                raise HTTPException(422, "Esta regra não admite exceção.")
            if ROLES[actor][1] != rule.get("authority"):
                raise HTTPException(403, f"Alçada insuficiente: a exceção desta regra é da {rule['authority']}.")
            if data.limit > rule["cap"]:
                raise HTTPException(422, f"A exceção excede o teto de {rule['cap']:g}% da regra {rule['name']}.")
            id = "EXC-" + uuid4().hex[:12]
            doc_id = "DOC-" + id
            text = f"{ROLES[actor][0]} autoriza multa de até {data.limit:g}% para {data.contract}. {data.justification}"
            scope = "Reutilização expressa para o mesmo fornecedor." if data.reusable else f"Exclusivo para {data.contract}."
            s.ingest(doc_id, {"Autorização": text, "Escopo": scope}, title="Autorização de exceção",
                     source="out", type="Aprovação", author=ROLES[actor][0], date=today(),
                     start=today(), end=data.end.isoformat() if data.end else None, status="aprovada",
                     version=1, authority=3, metadata={"simulated": True}, method="decisão humana")
            s.audit("Exceção solicitada", data.contract, actor, data.justification)
            result = save_exception(s, id, data.contract, doc_id, data.limit, today(), data.justification,
                                    data.end.isoformat() if data.end else None, data.reusable, "decisão humana",
                                    rule=data.rule, granted_by=actor)
            decision(s, c, actor, "Exceção aprovada", doc_id, [id, data.rule])
            s.audit("Exceção aprovada", data.contract, actor, id)
            outcome = {**result, "review": review(s, c, actor)}
            announce(s, f"Exceção de {data.limit:g}% concedida para {data.contract} por {ROLES[actor][0]}.")
        deliver()
        return outcome

    @app.post("/api/approvals", tags=["Decisões"])
    def approval(data: ApprovalRequest, actor: auth.Actor):
        holder = APPROVERS[data.field]
        with session(True) as s:
            delegated = actor != holder and delegation_active(s, holder, actor, data.field)
            if actor != holder and not delegated:
                raise HTTPException(403, "Perfil simulado sem autoridade para esta ação.")
            c = get(s, "contracts", data.contract)
            require_review(c)
            id = f"APR-{c['current']}-{data.field}"
            if s.get("approvals", id):
                raise HTTPException(409, "A aprovação desta versão já foi registrada.")
            finding = next((f for f in evaluate(s, c) if f["field"] == data.field), None)
            if not finding or finding["status"] != PENDING:
                raise HTTPException(409, "A aprovação deve corresponder a uma pendência da versão atual.")
            doc = "DOC-" + id
            name, department = ROLES[actor]
            s.ingest(doc, {"Aprovação": f"{name} registrou aprovação de {department} para {c['current']}."
                                        + (f" Em delegação de {ROLES[holder][0]}." if delegated else "")},
                     title="Aprovação · " + department, source="out", type="Aprovação", author=name,
                     date=today(), start=today(), end=None, status="aprovada", version=1, authority=3,
                     metadata={"simulated": True}, method="decisão humana")
            s.put("approvals", id, contract=c["id"], version=c["current"], field=data.field,
                  actor=actor, date=today(), document=doc, delegated_from=holder if delegated else None)
            s.node(id, "Approval", "Aprovação · " + department, document=doc)
            s.edge(id, c["id"], "APPROVAL_APPLIES_TO", doc, method="decisão humana")
            s.edge(id, actor, "APPROVAL_RECORDED_BY", doc, method="decisão humana")
            decision(s, c, actor, "Aprovação · " + department, doc, [id])
            s.audit("Aprovação registrada", c["id"], actor, department + (" (delegação)" if delegated else ""))
            result = review(s, c, actor)
            announce(s, f"{APPROVAL_LABELS[data.field]} aprovou {c['id']} ({c['current']}).")
            if result["ready"]:
                announce(s, f"Revisão de {c['id']} apta para encaminhamento à formalização.")
        deliver()
        return result

    def delegation_active(s, holder, actor, field):
        return any(d["holder"] == holder and d["to"] == actor and d["field"] == field and d.get("active")
                   for d in s.all("delegations"))

    @app.get("/api/delegations", tags=["Decisões"])
    def delegations():
        with session() as s:
            return s.all("delegations")

    @app.post("/api/delegations", tags=["Decisões"])
    def delegate(data: DelegationIn, actor: auth.Actor):
        """O titular da alçada de aprovação delega a outro perfil. Só o titular pode delegar."""
        if APPROVERS[data.field] != actor:
            raise HTTPException(403, "Só o titular da alçada pode delegar esta aprovação.")
        if data.to not in ROLES or data.to == actor:
            raise HTTPException(422, "Escolha outro perfil para a delegação.")
        with session(True) as s:
            id = "DEL-" + uuid4().hex[:10]
            record = s.put("delegations", id, holder=actor, to=data.to, field=data.field, active=True, date=today())
            s.audit("Delegação concedida", data.field, actor, f"para {data.to}")
            return record

    @app.delete("/api/delegations/{id}", tags=["Decisões"])
    def revoke_delegation(id: str, actor: auth.Actor):
        with session(True) as s:
            record = get(s, "delegations", id)
            if record["holder"] != actor:
                raise HTTPException(403, "Só o titular pode revogar a delegação.")
            record = s.put("delegations", id, **{**{k: v for k, v in record.items() if k != "id"}, "active": False})
            s.audit("Delegação revogada", record["field"], actor, f"de {record['to']}")
            return record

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
        ai_ready()
        with session() as s:
            contract = context_contract(s, data)
            documents = generation_documents(s, task, contract)
            network = graph(s, contract, 3)
            documents += legal_sources(s, task, contract, network) + process_sources(s, task, contract, network)
            names = process_names(s)
        nodes = {node["id"]: node["label"] for node in network["nodes"]}
        edges = {edge["id"]: edge for edge in network["edges"]}
        sources = []
        for doc in documents:
            target, via = doc.get("node", doc["id"]), doc.get("via")
            path = network["paths"].get(target, [])
            if via in network["paths"]:
                # Fundamento legal: o caminho passa pela regra (contrato → regra → norma).
                link = next((e["id"] for e in network["edges"] if {e["source"], e["target"]} == {via, target}), None)
                path = network["paths"][via] + [link] if link else path
            point = contract
            steps = []
            for id in path:
                edge = edges[id]
                forward = point == edge["source"]
                point = edge["target"] if forward else edge["source"]
                steps.append({"type": edge["type"], "reverse": not forward,
                              "id": point, "label": nodes[point]})
            if doc.get("ref") and steps:
                steps.append({"type": "NORM_HAS_ARTICLE", "reverse": False, "id": doc["id"],
                              "label": doc["ref"]["section"]})
            sources.append({"id": doc["id"], "title": doc["title"], "status": doc["status"],
                            "path": path, "steps": steps, "selection_reasons": doc["selection_reasons"],
                            **({"ref": doc["ref"]} if doc.get("ref") else {})})
        return task, contract, documents, sources, nodes.get(contract, contract), names

    def generate_query(task, contract, documents, sources, names, actor):
        result = synthesize(task, today(), documents, names=names, purpose="consulta contextual")
        record_calls(actor, result)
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
    def query_context(data: ContextRequest, actor: auth.Actor):
        task, contract, documents, sources, _, names = prepare_query(data)
        return generate_query(task, contract, documents, sources, names, actor)

    @app.post("/api/context/query/stream", tags=["Contexto"])
    def stream_query(data: ContextRequest, actor: auth.Actor):
        task, contract, documents, sources, label, names = prepare_query(data)
        masked_payload, _ = governance.mask_payload(context_payload(task, today(), documents), names)

        def events():
            yield json.dumps({"type": "context", "label": label, "documents": sources,
                              "payload": masked_payload}) + "\n"
            try:
                answer = generate_query(task, contract, documents, sources, names, actor)
                yield json.dumps({"type": "answer", "answer": answer}) + "\n"
            except HTTPException as error:
                yield json.dumps({"type": "error", "message": error.detail}) + "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/impact/analyze", tags=["Políticas"])
    @app.post("/api/impact/preview", tags=["Políticas"])
    def preview(actor: auth.Actor, data: ImpactRequest | None = None):
        """Impacto da política informada (ou da primeira minuta) sobre a carteira, com tarefas registradas."""
        permissions.require(actor, "impact:run")
        with session(True) as s:
            target = data.policy if data and data.policy else next(
                (p["document"] for p in s.all("policy_versions") if p["status"] == "minuta"), None)
            if not target:
                # Sem minuta pendente: devolve só as tarefas já registradas pelas publicações.
                return {"rows": [], "affected": 0, "changes": [], "policy": None, "tasks": s.all("impact_tasks")}
            try:
                result = impact(s, target)
            except ValueError as error:
                raise HTTPException(409, str(error)) from error
            s.audit("Análise de impacto executada", target, actor, f"{result['affected']} impactos potenciais")
            return {**result, "policy": target, "tasks": s.all("impact_tasks")}

    @app.get("/api/audit", tags=["Simulação"])
    def audit(entity: str = "", actor: str = "", type: str = "", contract: str = ""):
        with session() as s:
            return [e for e in reversed(s.all("audit_events")) if
                    (not entity or entity.casefold() in e["entity"].casefold()) and
                    (not contract or contract.casefold() in e["entity"].casefold()) and
                    (not actor or actor.casefold() in e["actor"].casefold()) and
                    (not type or normalize(type) in normalize(e["type"]))]

    @app.get("/api/audit/export", tags=["Simulação"])
    def audit_export(actor: auth.Actor):
        """Trilha de auditoria em CSV, para arquivo e conferência externa."""
        permissions.require(actor, "impact:run")
        with session() as s:
            rows = s.all("audit_events")
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow(["id", "data", "tipo", "entidade", "ator", "detalhe"])
        for row in rows:
            writer.writerow([row["id"], row.get("date", ""), row.get("type", ""), row.get("entity", ""),
                             row.get("actor", ""), row.get("detail", "")])
        return Response(("﻿" + buffer.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="auditoria.csv"'})

    @app.post("/api/evaluation/run", tags=["Contexto"])
    def evaluation(data: EvaluationRequest):
        with session(True) as s:
            result = benchmark(s, data.k)
            return s.put("evaluations", "latest", **result)

    @app.get("/api/evaluation/results", tags=["Contexto"])
    def evaluation_results():
        with session() as s:
            return s.get("evaluations", "latest")

    if (ROOT / "frontend" / "dist").is_dir():
        # Build da interface servido pela própria API (implantação em contêiner). Em desenvolvimento, o Vite serve.
        app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True), name="web")

    return app


def _valid_regex(value):
    import re as _re
    try:
        _re.compile(value)
        return True
    except _re.error:
        return False


def _valid_date(value):
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


class Reset(BaseModel):
    confirm: bool


class Login(BaseModel):
    profile: str = Field(max_length=20)


class ExceptionRequest(BaseModel):
    contract: str = Field(max_length=40)
    limit: float = Field(gt=0, le=100)
    justification: str = Field(min_length=10, max_length=1500)
    end: date | None = None
    reusable: bool = False
    rule: str = Field(default="RULE-001", max_length=40)

    @model_validator(mode="after")
    def check_end(self):
        if self.end and self.end < date.fromisoformat(today()):
            raise ValueError("Validade anterior à data da simulação.")
        if len(self.justification.strip()) < 10:
            raise ValueError("Informe a justificativa da exceção.")
        return self


class ApprovalRequest(BaseModel):
    contract: str = Field(max_length=40)
    field: str = Field(pattern=r"^(finance|privacy|security)$")


class DelegationIn(BaseModel):
    to: str = Field(max_length=20)
    field: str = Field(pattern=r"^(finance|privacy|security)$")


class ContextRequest(BaseModel):
    task: str = Field(default="", max_length=1500)
    contract: str | None = Field(default=None, max_length=40)


class ProcessAnalysis(BaseModel):
    mode: str = Field(default="resumo", pattern=r"^(resumo|criticos|legais|acusacao|defesa|contratos|providencias)$")


class EvaluationRequest(BaseModel):
    k: int = Field(default=5, ge=1, le=20)


class ExtractionRequest(BaseModel):
    document: str = Field(max_length=80)


class VersionRequest(BaseModel):
    extraction: str = Field(max_length=80)
    fields: dict[str, Any] = Field(default_factory=dict)


class ImpactRequest(BaseModel):
    policy: str | None = Field(default=None, max_length=80)


class RuleIn(BaseModel):
    key: str | None = Field(default=None, max_length=40)
    name: str = Field(min_length=3, max_length=120)
    field: str = Field(min_length=2, max_length=40)
    operator: Literal["max", "min", "eq", "between", "in", "exists", "regex", "date_max", "approval"]
    expected: Any = None
    condition: str | None = Field(default=None, max_length=40)
    threshold: float | None = None
    severity: Literal["alta", "média", "baixa"] = "média"
    department: str = Field(min_length=2, max_length=60)
    section: str = Field(default="1", max_length=20)
    clause: str = Field(default="1", max_length=20)
    cap: float | None = Field(default=None, ge=0, le=100)
    authority: str | None = Field(default=None, max_length=60)
    suggestion: str | None = Field(default=None, max_length=400)
    informal: bool = False


class DraftIn(BaseModel):
    label: str = Field(min_length=2, max_length=20)
    rules: list[RuleIn] = Field(min_length=1, max_length=40)


app = create_app()
