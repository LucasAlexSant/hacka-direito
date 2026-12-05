from contextlib import asynccontextmanager, contextmanager
from datetime import date, timedelta
import csv
import hashlib
import io
import json
import logging
import re
import threading
import time
from pathlib import PureWindowsPath
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator

from . import auth, cnpj as cnpjlib, contracts as contractlib, datajud, exports, extraction, governance, jobs as jobslib, llm, notify
from . import arguments as argslib, notes as notelib, prazos, consistency, hearing, permissions, tasks as tasklib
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
SECRET_AI = ("Processo em segredo de justiça: configure e aprove o modelo local (LEXGRAPH_LOCAL_LLM_URL) "
             "para usar IA nesta sala.")


def blank(value):
    """Campo de formulário vazio conta como ausente."""
    return (value.strip() or None) if isinstance(value, str) else value


def ai_only(record):
    """Sala em segredo de justiça só usa o modelo local."""
    return {"local"} if record and record.get("secret") else None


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
        jobs.recover()
        with session(True) as s:
            if not s.get("simulation_state", "state"):
                seed(s)
            elif s.corpus:
                link_basis(s)  # bancos criados antes da base legal das regras
            cases.migrate(s)  # registros de peça única viram sala (idempotente)
        if corpus.available:
            threading.Thread(target=warm, args=(corpus,), daemon=True).start()
        yield
        corpus.close()

    app = FastAPI(title="LexGraph", version="1.1.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    jobs = jobslib.Jobs(session)

    @app.exception_handler(cases.UploadError)
    async def upload_refused(_request, error):
        """Recusas das regras de processo (CNJ, peça repetida, data, polo) viram 4xx com o motivo."""
        return JSONResponse({"detail": error.message}, status_code=error.status)

    @app.exception_handler(tasklib.TaskError)
    async def task_refused(_request, error):
        """Recusas das regras de tarefa e prazo (data, unidade, situação) viram 4xx com o motivo."""
        return JSONResponse({"detail": error.message}, status_code=error.status)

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

    def ai_ready(record=None):
        """Recusa a chamada de IA sem provedor permitido aprovado e configurado. Sala em segredo: só o modelo local."""
        if record and record.get("secret"):
            if not llm.available({"local"}):
                raise HTTPException(503, SECRET_AI)
            return
        if not llm.available():
            raise HTTPException(503, "Configure NEURALAKE_API_KEY e aprove o provedor em "
                                     "LEXGRAPH_APPROVED_PROVIDERS para gerar respostas com IA.")

    def process_names(s):
        """Nomes de pessoas físicas das partes de todos os processos: saem mascarados em qualquer envio."""
        return [name for p in s.all("processes") for name in cases.mask_names(p)]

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
                                                 ("brasilapi", "BrasilAPI (situação do CNPJ)"),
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
    def documents(actor: auth.Actor, q: str = "", source: str = "", status: str = "", type: str = ""):
        with session() as s:
            hidden = {p["id"] for p in s.all("processes") if not cases.can_see(p, actor)}
            rows = [d for d, _ in search(s, q)] if q.strip() else s.all("documents")
            # Peças de sala que o ator não vê não aparecem na listagem.
            rows = [d for d in rows if (d.get("metadata") or {}).get("process") not in hidden]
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
    def document(id: str, actor: auth.Actor):
        if id.startswith(PREFIX):
            item = corpus.document(id)
            if not item:
                raise HTTPException(404, f"Norma indisponível no acervo: {id}")
            with session() as s:
                item["relationships"] = [e for e in s.all("relationships") if e["target"] == id]
            return item
        with session() as s:
            item = get(s, "documents", id)
            process = (item.get("metadata") or {}).get("process")
            if process and not cases.can_see(s.get("processes", process) or {}, actor):
                raise HTTPException(404, "Documento não encontrado.")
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
            if process:
                # Peça de sala: sai só a peça; a sala continua, com os agregados recalculados.
                room(s, process, actor, write=True)
                record = cases.remove_document(s, process, id, actor)
                argslib.drop_document(s, record, id)
                return {"id": id, "removed": True, "process": process}
            if s.referenced(id):
                raise HTTPException(409, "Documento citado em decisão, exceção, aprovação ou versão contratual. Não pode ser removido.")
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
    def contract_basis(id: str, actor: auth.Actor):
        """Base legal de cada regra (dispositivos do acervo) e alertas jurídicos: litígios com o fornecedor
        e normas revogadas citadas no contrato. Só aparecem as salas que o ator pode ver."""
        with session() as s:
            return contract_legal(s, get(s, "contracts", id), actor)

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
        situated = cases.situation(s, record)
        return {**record, "similar": cases.similar(s, record), "case_documents": cases.case_documents(s, record),
                "contract_status": {id: (c := s.get("contracts", id)) and {"status": c["status"],
                                                                           "supplier": c["supplier"]}
                                    for id in record["contracts"]},
                "today": today(), "situation": situated,
                "readiness": cases.readiness(s, record, situated), "pendencias": cases.pendencias(s, record),
                "focus": cases.focus(record)}

    def room(s, id, actor, write=False):
        """Sala acessível ao ator. Quem não está na equipe e não tem `process:all` recebe 404, para não revelar
        que a sala existe. Com `write`, exige também `process:write`."""
        record = s.get("processes", id)
        if not record or not cases.can_see(record, actor):
            raise HTTPException(404, "Processo não encontrado.")
        if write:
            permissions.require(actor, "process:write")
        return record

    def pieces_or_409(record):
        """Análise e consistência leem a peça principal: sala sem peça não tem o que analisar."""
        if not record.get("documents"):
            raise HTTPException(409, "A sala ainda não tem peças. Anexe uma peça antes de analisar.")
        return record

    def members_view(members):
        return [{"actor": m, "name": ROLES[m][0] if m in ROLES else m,
                 "department": ROLES[m][1] if m in ROLES else ""} for m in members]

    # ---------------------------------------------------------------- processos

    @app.get("/api/processes", tags=["Processos"])
    def list_processes(actor: auth.Actor):
        """Salas que o ator vê, nesta ordem: as com tarefa vencida; depois, pelo próximo prazo (sem prazo, no fim);
        depois, as mais recentes. Cada sala traz `next_due`, `overdue` e `due_soon` (prazo até o horizonte de aviso),
        e `pendencias`: o resumo de `processes.pendencias`, com `code`, `label`, `count` e `tab`, sem `ids`."""
        with session() as s:
            rolls = tasklib.rollup(s.all("case_tasks"), today())
            rows = []
            for p in s.all("processes"):
                if not cases.can_see(p, actor):
                    continue
                roll = rolls.get(p["id"], {"next_due": None, "overdue": 0})
                due_soon = bool(roll["next_due"] and roll["next_due"] <= tasklib.horizon(p.get("court")))
                resumo = [{k: item[k] for k in ("code", "label", "count", "tab")} for item in cases.pendencias(s, p)]
                rows.append({**cases.summary(p), **roll, "due_soon": due_soon, "pendencias": resumo})
            rows.sort(key=lambda r: r.get("updated") or r.get("date") or "", reverse=True)
            rows.sort(key=lambda r: (r["overdue"] == 0, r["next_due"] is None, r["next_due"] or ""))
            return rows

    @app.post("/api/processes/rooms", tags=["Processos"], status_code=201)
    def create_room(data: RoomIn, actor: auth.Actor):
        """Cria a sala com número CNJ (validado) ou sem número, com partes, ficha, equipe e prazo opcionais. Tudo numa
        transação: se algo falhar, nada é gravado. Sem título, o título sai das partes declaradas."""
        permissions.require(actor, "process:write")
        if unknown := [m for m in (data.members or []) if m not in ROLES]:
            raise HTTPException(422, f"Perfil desconhecido: {', '.join(unknown)}.")
        with session(True) as s:
            record = cases.create(s, actor, number=data.number, title=data.title, client_side=data.client_side,
                                  client_party=data.client_party, secret=data.secret,
                                  parties=None if data.parties is None else [p.model_dump() for p in data.parties],
                                  profile=data.profile.model_dump(exclude_unset=True) if data.profile else None,
                                  members=data.members)
            if data.deadline:
                deadline = data.deadline
                tasklib.create(s, record, actor, title=deadline.title, kind="prazo", start=deadline.start,
                               amount=deadline.amount, unit=deadline.unit, owner=owner_or_422(record, deadline.owner),
                               origin={"type": "manual", "ref": None})
            return process_detail(s, record)

    @app.get("/api/processes/cnj", tags=["Processos"])
    def check_cnj(actor: auth.Actor, number: str = Query(..., max_length=40)):
        """Confere o número CNJ sem criar sala. `room` diz se já existe sala e, para quem não é da equipe, esconde o
        ID e o título. `datajud` diz se a consulta ao DataJud está liberada."""
        main, _ = cases.parse_cnj(number)
        if not main:
            raise HTTPException(422, "Número CNJ inválido: use o formato NNNNNNN-DD.AAAA.J.TR.OOOO.")
        with session() as s:
            found = cases.find_by_number(s, main["number"])
            if found is None:
                room_view = None
            elif cases.can_see(found, actor):
                room_view = {"id": found["id"], "title": found["title"], "visible": True}
            else:
                room_view = {"visible": False}
        return {**main, "room": room_view, "datajud": datajud.blocked() is None}

    @app.post("/api/processes/lookup", tags=["Processos"])
    def lookup_datajud(data: LookupIn, actor: auth.Actor):
        """Consulta o DataJud para preencher o pré-cadastro, sem criar sala. Mesmas recusas de `sync_datajud`:
        503 bloqueado, 422 número inválido, 502 falha da API, 404 sem resultado."""
        permissions.require(actor, "process:write")
        reason = datajud.blocked()
        if reason:
            raise HTTPException(503, reason)
        main = cases.cnj_or_422(data.number)
        try:
            body = datajud.fetch(main["number"], main["court"], datajud.api_key())
        except datajud.DataJudError as error:
            raise HTTPException(502, str(error)) from error
        found = datajud.case_data(body)
        with session(True) as s:
            governance.record(s, actor, {"purpose": "pré-cadastro DataJud", "prompt_version": "datajud",
                                         "sha256": governance.digest([main["number"]]), "bytes": len(main["number"]),
                                         "documents": [], "masked": 0,
                                         "attempts": [{"provider": "datajud", "status": "ok", "latency_ms": 0}],
                                         "provider": "datajud", "model": "DataJud", "status": "ok", "latency_ms": 0})
        if found is None:
            raise HTTPException(404, "Processo não encontrado no DataJud.")
        return found

    @app.post("/api/processes", tags=["Processos"])
    async def attach_process(actor: auth.Actor, file: UploadFile = File(...), piece: str | None = Form(None),
                             side: str | None = Form(None), filed: str | None = Form(None)):
        """Anexa uma peça processual (PDF com texto, TXT, Markdown ou JSON do DataJud). Com sala de mesmo número
        CNJ, a peça entra nela; sem sala, cria uma."""
        permissions.require(actor, "process:write")
        name = PureWindowsPath(file.filename or "").name
        payload = await file.read(cases.MAX_BYTES + 1)
        if len(payload) > cases.MAX_BYTES:
            raise HTTPException(413, "O limite é 15 MiB.")
        text, pages = await run_in_threadpool(cases.read, name, payload)
        with session(True) as s:
            record, doc, matched = cases.attach(s, name, text, PureWindowsPath(name).suffix.lower(), len(payload),
                                                pages, actor, piece=blank(piece), side=blank(side), filed=blank(filed))
            return {**process_detail(s, record), "added": doc["id"], "matched": matched}

    @app.post("/api/processes/sample", tags=["Processos"])
    def attach_sample(actor: auth.Actor, completo: bool = Query(False)):
        """Anexa a demonstração (Nexora × DataCloud). Sem `completo`, só a contestação. Com `completo=true`, a sala
        com inicial, contestação, réplica e decisão saneadora, cada uma com polo e data de protocolo. Peça já
        anexada não se repete."""
        permissions.require(actor, "process:write")
        pieces = [("processo-exemplo.md", None, None, None)]
        if completo:
            pieces = [("processo-exemplo-inicial.md", "petição inicial", "Polo ativo", "2025-01-20"),
                      ("processo-exemplo.md", "contestação", "Polo passivo", "2025-03-06"),
                      ("processo-exemplo-replica.md", "réplica", "Polo ativo", "2025-04-02"),
                      ("processo-exemplo-decisao.md", "decisão interlocutória", "Juízo", "2025-05-15")]
        with session(True) as s:
            record = None
            for name, piece, side, filed in pieces:
                text = (ROOT / "data/fixtures" / name).read_text(encoding="utf-8")
                _, digest = cases.digest_of(text)
                existing = s.get("documents", f"DOC-PROC-{digest}")
                if existing:
                    record = s.get("processes", cases.meta(existing)["process"])
                    continue
                record, _, _ = cases.attach(s, name, text, ".md", len(text.encode()), actor=actor, synthetic=True,
                                            piece=piece, side=side, filed=filed)
            if completo and record:
                # Ficha da demonstração: cliente Nexora (polo ativo), contrária DataCloud, contrato e responsável.
                record = cases.save(s, record["id"], client={"side": "Polo ativo", "party": None})
                record = cases.set_parties(s, record, [
                    {"name": "Nexora Serviços Financeiros S.A.", "side": "Polo ativo", "role": "autora", "client": True},
                    {"name": "DataCloud Tecnologia Ltda.", "side": "Polo passivo", "role": "ré"}], actor)
                record = cases.save(s, record["id"], profile=cases.profile_merge(s, record, {
                    "area": "empresarial", "phase": "saneamento", "risk": "possível",
                    "owner": actor if actor in record.get("members", []) else None, "contracts": [MAIN],
                    "objective": "Receber a cláusula penal e os prejuízos do incidente; avaliar proposta de acordo."}))
                record = cases.refresh(s, record["id"], changed=False)
            return process_detail(s, record)

    @app.get("/api/processes/{id}", tags=["Processos"])
    def process(id: str, actor: auth.Actor):
        with session() as s:
            return process_detail(s, room(s, id, actor))

    @app.patch("/api/processes/{id}", tags=["Processos"])
    def update_room(id: str, data: RoomPatch, actor: auth.Actor):
        """Título, lado do cliente, parte do cliente, segredo de justiça e ficha (`profile`, mesclado campo a campo).
        Título vazio volta ao automático, que sai das partes declaradas. Quem não é da equipe recebe 404."""
        with session(True) as s:
            record = room(s, id, actor, write=True)
            changes = data.model_dump(exclude_unset=True)
            profile_changes = changes.pop("profile", None)
            declared = [dict(p) for p in record.get("declared_parties") or []]
            if "title" in changes:
                title = (changes["title"] or "").strip()[:160]
                changes["title"] = title or cases.auto_title(record.get("number"), declared)
                changes["title_auto"] = not title
            if "client_side" in changes or "client_party" in changes:
                client = dict(record.get("client") or {"side": None, "party": None})
                if "client_side" in changes:
                    side = cases.client_or_422(changes.pop("client_side"))
                    if side and any(p.get("client") and p["side"] != side for p in declared):
                        raise HTTPException(422, "A parte cliente está em outro polo. Troque a parte cliente antes "
                                                 "de trocar o polo do cliente.")
                    client["side"] = side
                if "client_party" in changes:
                    name = (changes.pop("client_party") or "").strip()[:160]
                    clients = [p for p in declared if p.get("client")]
                    if name and clients:
                        clients[0]["name"] = name
                    elif name:
                        client["side"] = client.get("side") or "Polo ativo"
                        declared.append({"id": None, "name": name, "side": client["side"], "role": None, "doc": None,
                                         "client": True, "counsel": None})
                    else:
                        for p in clients:
                            p["client"] = False
                changes["client"] = client
                changes["declared_parties"] = cases.party_rows(declared, client.get("side"))
            if "secret" in changes:
                changes["secret"] = bool(changes["secret"])
            if profile_changes is not None:
                changes["profile"] = cases.profile_merge(s, record, profile_changes)
            cases.save(s, id, **changes)
            cases.refresh(s, id, changed=False)
            # A auditoria guarda só os nomes dos campos, nunca os valores (ficha inclui dados de pessoas).
            fields = [k for k in changes if k not in ("profile", "declared_parties")]
            fields += [f"profile.{k}" for k in (profile_changes or {})]
            s.audit("Sala atualizada", id, actor, ", ".join(sorted(fields)))
            return process_detail(s, s.get("processes", id))

    @app.put("/api/processes/{id}/parties", tags=["Processos"])
    def set_parties(id: str, data: PartiesIn, actor: auth.Actor):
        """Substitui as partes declaradas da sala e recalcula. Marca de cliente precisa estar no mesmo polo."""
        with session(True) as s:
            record = room(s, id, actor, write=True)
            cases.set_parties(s, record, [p.model_dump() for p in data.parties], actor)
            return process_detail(s, s.get("processes", id))

    @app.delete("/api/processes/{id}", tags=["Processos"])
    def remove_process(id: str, actor: auth.Actor):
        """Remove a sala, as peças e as relações delas no grafo. As normas do acervo são mantidas."""
        permissions.require(actor, "process:delete")
        with session(True) as s:
            record = room(s, id, actor)
            if any(s.referenced(doc_id) for doc_id in record.get("documents", [])):
                raise HTTPException(409, "Documento citado em decisão, exceção, aprovação ou versão contratual. "
                                         "Não pode ser removido.")
            cases.detach(s, record, actor)
            return {"id": id, "removed": True}

    @app.post("/api/processes/{id}/documents", tags=["Processos"])
    async def add_piece(id: str, actor: auth.Actor, file: UploadFile = File(...), piece: str | None = Form(None),
                        side: str | None = Form(None), filed: str | None = Form(None)):
        """Anexa outra peça à sala. Tipo, polo e data de protocolo podem ser corrigidos depois com PATCH."""
        with session() as s:
            room(s, id, actor, write=True)
        name = PureWindowsPath(file.filename or "").name
        payload = await file.read(cases.MAX_BYTES + 1)
        if len(payload) > cases.MAX_BYTES:
            raise HTTPException(413, "O limite é 15 MiB.")
        text, pages = await run_in_threadpool(cases.read, name, payload)
        with session(True) as s:
            room(s, id, actor, write=True)
            record, doc = cases.add_document(s, id, name, text, PureWindowsPath(name).suffix.lower(), len(payload),
                                             pages, actor, piece=blank(piece), side=blank(side), filed=blank(filed))
            return {**process_detail(s, record), "added": doc["id"]}

    @app.patch("/api/processes/{id}/documents/{doc}", tags=["Processos"])
    def edit_piece(id: str, doc: str, data: PieceIn, actor: auth.Actor):
        with session(True) as s:
            record = room(s, id, actor, write=True)
            if doc not in record.get("documents", []):
                raise HTTPException(404, "Peça não encontrada nesta sala.")
            changes = {key: blank(value) for key, value in data.model_dump(exclude_unset=True).items()}
            return process_detail(s, cases.update_piece(s, id, doc, changes, actor))

    @app.delete("/api/processes/{id}/documents/{doc}", tags=["Processos"])
    def delete_piece(id: str, doc: str, actor: auth.Actor):
        """Tira a peça da sala. A sala continua; os agregados e as arestas são recalculados."""
        with session(True) as s:
            record = room(s, id, actor, write=True)
            if doc not in record.get("documents", []):
                raise HTTPException(404, "Peça não encontrada nesta sala.")
            record = cases.remove_document(s, id, doc, actor)
            argslib.drop_document(s, record, doc)
            return process_detail(s, record)

    @app.get("/api/processes/{id}/members", tags=["Processos"])
    def process_members(id: str, actor: auth.Actor):
        with session() as s:
            return members_view(room(s, id, actor).get("members", []))

    @app.put("/api/processes/{id}/members", tags=["Processos"])
    def set_process_members(id: str, data: MembersIn, actor: auth.Actor):
        """Define a equipe da sala. Quem edita continua na lista. Perfil fora do cadastro: 422."""
        with session(True) as s:
            room(s, id, actor, write=True)
            unknown = [m for m in data.members if m not in ROLES]
            if unknown:
                raise HTTPException(422, f"Perfil desconhecido: {', '.join(unknown)}.")
            members = list(dict.fromkeys([*data.members, actor]))
            cases.save(s, id, members=members)
            s.audit("Equipe da sala alterada", id, actor, ", ".join(members))
            return members_view(members)

    def source_view(doc):
        """Fonte como a interface mostra: sem o texto, que fica no servidor."""
        keys = ("id", "title", "status", "ref", "origin", "steps")
        return {k: doc[k] for k in keys if k in doc}

    def run_analysis(record, mode, ids, actor):
        """Pipeline de uma análise: trechos das peças da sala, leis do grafo, síntese com IA e conferência das leis
        que a resposta cita fora das fontes. Levanta RuntimeError se a IA não devolver análise com fontes verificáveis."""
        with session() as s:
            documents, facts = cases.analysis_sources(s, record, mode, ids)
        title, task = cases.task(record, mode)
        names = cases.mask_names(record)
        result = synthesize(task, today(), documents, facts=facts, words=cases.mode_words(mode), chars=12000,
                            guidance=cases.GUIDANCE, names=names, purpose=f"análise de processo · {mode}",
                            only=ai_only(record))
        record_calls(actor, result)
        if result["status"] != "generated":
            raise RuntimeError("O NeuraLake não retornou uma análise com fontes verificáveis. Tente novamente.")
        with session() as s:
            outside = cases.unverified(s, record, result["answer"], documents)
        view = [source_view(doc) for doc in documents]
        cited = set(result["sources"])
        return {**result, "mode": mode, "title": title, "unverified": outside,
                "documents": [doc for doc in view if doc["id"] in cited],
                "legal": [doc for doc in view if doc["id"].startswith("LEX")]}

    @app.post("/api/processes/{id}/analyze", tags=["Processos"])
    def analyze_process(id: str, data: ProcessAnalysis, actor: auth.Actor):
        """Análise síncrona das peças da sala (escopo `todas`). Mantida por compatibilidade: a interface usa
        `POST /api/processes/{id}/analyses`, que roda como tarefa e fica registrada com as peças usadas."""
        with session() as s:
            record = pieces_or_409(room(s, id, actor))
            ai_ready(record)
            mode = cases.resolve_mode(record, data.mode)
            ids = [d["id"] for d in cases.scope_checked(s, record, "todas")]
        try:
            return run_analysis(record, mode, ids, actor)
        except RuntimeError as error:
            raise HTTPException(502, str(error)) from error

    @app.post("/api/processes/{id}/analyses", tags=["Processos"], status_code=202)
    def create_analysis(id: str, data: AnalysisIn, actor: auth.Actor):
        """Análise das peças da sala como tarefa. Escopo `todas`, `selecao` (peças escolhidas) ou
        `desde_ultima_decisao`. Grava em `case_analyses` com as peças usadas e o hash de cada uma."""
        with session() as s:
            record = pieces_or_409(room(s, id, actor))
            ai_ready(record)
            mode = cases.resolve_mode(record, data.mode)
            docs = cases.scope_checked(s, record, data.scope, data.documents)
            snap = cases.snapshot(docs)
            ids = [d["id"] for d in docs]
            key = jobslib.cache_key("analise", id, mode, data.scope, json.dumps(snap, sort_keys=True), llm.PROMPT_VERSION)

        def work(report):
            report("gerando a análise")
            result = run_analysis(record, mode, ids, actor)
            report("gravando a análise")
            entry = {"id": "ANL-" + uuid4().hex[:12], "process": id, "mode": mode, "scope": data.scope,
                     "documents": ids, "snapshot": snap, "result": result, "actor": actor, "date": today()}
            with session(True) as s:
                s.put("case_analyses", entry["id"], **{k: v for k, v in entry.items() if k != "id"})
            return entry

        return jobs.submit("analise", key, actor, work)

    @app.get("/api/processes/{id}/analyses", tags=["Processos"])
    def list_analyses(id: str, actor: auth.Actor):
        """Análises da sala, a mais recente primeiro. `outdated` indica que uma peça usada mudou ou saiu do escopo;
        `new_documents` lista as peças que entraram no escopo depois."""
        with session() as s:
            record = room(s, id, actor)
            rows = sorted((a for a in s.all("case_analyses") if a["process"] == id),
                          key=lambda a: (a["date"], a["id"]), reverse=True)
            out = []
            for item in rows:
                now = cases.snapshot(cases.scope_pieces(s, record, item["scope"], item["documents"]))
                known = {entry["id"] for entry in item["snapshot"]}
                out.append({**item, "outdated": now != item["snapshot"],
                            "new_documents": [entry["id"] for entry in now if entry["id"] not in known]})
            return out

    @app.post("/api/processes/{id}/analyses/{aid}/tasks", tags=["Processos"])
    def analysis_tasks(id: str, aid: str, actor: auth.Actor):
        """Próximos passos viram propostas de tarefa: cada item numerado da análise de modo `providencias` vira uma
        tarefa `proposta`, com origem `analise`. Devolve só as propostas criadas nesta chamada; repetir não duplica."""
        with session(True) as s:
            record = room(s, id, actor, write=True)
            row = s.get("case_analyses", aid)
            if not row or row["process"] != id:
                raise HTTPException(404, "Análise não encontrada nesta sala.")
            return tasklib.from_analysis(s, record, {"id": aid, **row}, actor)

    @app.post("/api/processes/{id}/hearing/prep", tags=["Processos"])
    def hearing_prep(id: str, data: HearingPrepIn, actor: auth.Actor):
        """Dossiê da audiência e pontos fracos das teses escolhidas (simulador, fase 1). Só lê a sala: sem IA, sem
        gravação e sem envio a provedor."""
        with session() as s:
            record = pieces_or_409(room(s, id, actor))
            return hearing.dossier(s, record, data.theses, data.rascunho)

    @app.post("/api/processes/{id}/hearing/simulations", tags=["Processos"], status_code=202)
    def create_simulation(id: str, data: HearingPrepIn, actor: auth.Actor):
        """Simulação da audiência com os três agentes (fase 2), como tarefa. As recusas são as da preparação (409 e 422);
        sem provedor aprovado, 503 antes de qualquer envio. Grava em `hearing_simulations` e na governança."""
        with session() as s:
            record = pieces_or_409(room(s, id, actor))
            rascunho = hearing.draft_text(data.rascunho)
            dossier = hearing.dossier(s, record, data.theses, rascunho)
            ai_ready(record)
            snap = cases.snapshot(cases.ordered(s, record))
            # `theses` guarda só os IDs do quadro; o rascunho vai como texto, e o texto entra em `arguments_hash`.
            theses = sorted(t["id"] for t in dossier["theses"] if t["id"] != hearing.DRAFT_ID)
            arguments = hearing.arguments_hash(dossier)
            key = jobslib.cache_key("simulacao", id, ",".join(theses), json.dumps(snap, sort_keys=True), arguments,
                                    hearing.PROMPT_VERSION)
        only = ai_only(record)

        def work(report):
            report("simulando a audiência")
            log = []
            try:
                with session() as s:
                    result = hearing.simulate(s, record, dossier, log=log, only=only)
                report("gravando a simulação")
                used = [t for t in log if t.get("provider")]
                entry = {"id": "SIM-" + uuid4().hex[:12], "process": id, "theses": theses, "rascunho": rascunho,
                         "client": dossier["client"], "snapshot": snap, "arguments_hash": arguments,
                         "dossier": dossier, "result": result,
                         "provider": used[-1]["provider"] if used else None,
                         "model": used[-1].get("model") if used else None, "prompt_version": hearing.PROMPT_VERSION,
                         "actor": actor, "date": today(), "created": time.time()}
                with session(True) as s:
                    s.put("hearing_simulations", entry["id"], **{k: v for k, v in entry.items() if k != "id"})
                return entry
            finally:
                # A telemetria vai para a governança mesmo se a simulação falhar no meio.
                with session(True) as s:
                    for telemetry in log:
                        governance.record(s, actor, telemetry)

        return jobs.submit("simulacao", key, actor, work)

    @app.get("/api/processes/{id}/hearing/simulations", tags=["Processos"])
    def list_simulations(id: str, actor: auth.Actor):
        """Simulações da sala, a mais recente primeiro. `outdated` indica que as peças ou as teses escolhidas mudaram
        desde a simulação (`hearing.outdated`)."""
        with session() as s:
            record = room(s, id, actor)
            rows = [{**row, "outdated": hearing.outdated(s, record, row)}
                    for row in s.all("hearing_simulations") if row["process"] == id]
        return sorted(rows, key=lambda row: (row["date"], row.get("created", 0)), reverse=True)

    @app.get("/api/processes/{id}/hearing/simulations/{sim}", tags=["Processos"])
    def get_simulation(id: str, sim: str, actor: auth.Actor):
        """Uma simulação da sala, com `outdated`."""
        with session() as s:
            record = room(s, id, actor)
            row = s.get("hearing_simulations", sim)
            if not row or row["process"] != id:
                raise HTTPException(404, "Simulação não encontrada nesta sala.")
            return {**row, "outdated": hearing.outdated(s, record, row)}

    @app.delete("/api/processes/{id}/hearing/simulations/{sim}", tags=["Processos"])
    def delete_simulation(id: str, sim: str, actor: auth.Actor):
        """Apaga uma simulação da sala. Pode quem a criou; os outros precisam de `process:write` na sala (403 sem
        isso). Simulação de outra sala ou inexistente: 404."""
        with session(True) as s:
            row = s.get("hearing_simulations", sim)
            if not row or row["process"] != id:
                raise HTTPException(404, "Simulação não encontrada nesta sala.")
            room(s, id, actor, write=row["actor"] != actor)
            s.drop("hearing_simulations", sim)
            s.audit("Simulação removida", id, actor, sim)
            return {"id": sim, "removed": True}

    @app.get("/api/processes/{id}/hearing/simulations/{sim}/roteiro.docx", tags=["Processos"])
    def hearing_script_docx(id: str, sim: str, actor: auth.Actor):
        """Roteiro da audiência em DOCX, lido da simulação gravada: não chama IA nem rede. Sala sem acesso ou simulação
        de outra sala: 404. Simulação sem resposta do modelo (`unavailable`): 409, sem roteiro para exportar."""
        with session() as s:
            record = room(s, id, actor)
            row = s.get("hearing_simulations", sim)
            if not row or row["process"] != id:
                raise HTTPException(404, "Simulação não encontrada nesta sala.")
            if row["result"].get("status") == "unavailable":
                raise HTTPException(409, "A simulação não teve resposta do modelo, então não há roteiro para exportar.")
            titles = {doc["id"]: doc["title"] for doc in cases.ordered(s, record)}
        body = exports.hearing_script(record, row, titles)
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="roteiro-{sim}.docx"'})

    @app.post("/api/processes/{id}/hearing/simulations/{sim}/treino", tags=["Processos"], status_code=202)
    def train_answer(id: str, sim: str, data: HearingTrainIn, actor: auth.Actor):
        """Modo treino (fase 4): o juiz aponta as lacunas da resposta escrita do advogado a uma pergunta da simulação,
        como tarefa. Recusas antes do job: 404 (sala sem acesso ou simulação de outra sala), 409 (simulação sem resposta
        do modelo, ou perguntas da tese indisponíveis), 422 (tese fora da simulação, pergunta fora da lista, resposta
        vazia) e 503 (sem provedor aprovado). A resposta não é gravada: só a telemetria vai para a governança."""
        with session() as s:
            record = room(s, id, actor)
            row = s.get("hearing_simulations", sim)
            if not row or row["process"] != id:
                raise HTTPException(404, "Simulação não encontrada nesta sala.")
            if row["result"].get("status") == "unavailable":
                raise HTTPException(409, "A simulação não teve resposta do modelo, então não há perguntas para treinar.")
            block = row["result"]["por_tese"].get(data.tese)
            if block is None:
                raise HTTPException(422, "Tese fora desta simulação.")
            questions = block["perguntas"]
            if hearing.is_unavailable(questions):
                raise HTTPException(409, "As perguntas desta tese não tiveram resposta do modelo, então não há o que treinar.")
            if data.pergunta >= len(questions):
                raise HTTPException(422, "Pergunta fora da lista desta simulação.")
            answer = data.resposta.strip()
            if not answer:
                raise HTTPException(422, "Escreva a resposta antes de enviar ao juiz.")
            ai_ready(record)
            key = jobslib.cache_key("treino", id, sim, data.tese, data.pergunta,
                                    hashlib.sha256(answer.encode()).hexdigest(), hearing.PROMPT_VERSION)
        only = ai_only(record)

        def work(report):
            report("o juiz está lendo a resposta")
            log = []
            try:
                with session() as s:
                    return hearing.train(s, record, row, data.tese, data.pergunta, answer, log=log, only=only)
            finally:
                # A telemetria vai para a governança mesmo se a chamada falhar no meio. A resposta não entra no job.
                with session(True) as s:
                    for telemetry in log:
                        governance.record(s, actor, telemetry)

        return jobs.submit("treino", key, actor, work)

    @app.post("/api/processes/{id}/documents/{doc}/digest", tags=["Processos"], status_code=202)
    def digest_piece(id: str, doc: str, actor: auth.Actor):
        """Resumo da peça por IA, como tarefa. O resumo não é fonte: nas análises ele entra como `resumos_das_pecas`."""
        with session() as s:
            record = room(s, id, actor, write=True)
            if doc not in record.get("documents", []):
                raise HTTPException(404, "Peça não encontrada nesta sala.")
            document = s.get("documents", doc)
            ai_ready(record)
            names = cases.mask_names(record)
            key = jobslib.cache_key("resumo", document["hash"], llm.PROMPT_VERSION, doc)
        only = ai_only(record)

        def work(report):
            report("resumindo a peça")
            result = synthesize(cases.DIGEST_TASK, today(), cases.digest_source(document), words=150,
                                chars=cases.DIGEST_CHARS, names=names, purpose="resumo de peça", only=only)
            record_calls(actor, result)
            if result["status"] != "generated":
                raise RuntimeError("O modelo não devolveu um resumo com fontes verificáveis. Tente novamente.")
            entry = {"document": doc, "hash": document["hash"], "answer": result["answer"],
                     "sources": result["sources"], "date": today()}
            with session(True) as s:
                s.put("digests", f"{doc}:{llm.PROMPT_VERSION}", **entry)
            return {"id": f"{doc}:{llm.PROMPT_VERSION}", **entry}

        return jobs.submit("resumo", key, actor, work)

    @app.post("/api/processes/{id}/ask", tags=["Processos"])
    def ask_room(id: str, data: ChatIn, actor: auth.Actor):
        """Pergunta sobre a sala. Responde em NDJSON: `context` (fontes), depois `answer` ou `error`. Cada pergunta
        e resposta fica no histórico da sala. Quem não está na equipe recebe 404."""
        question = data.question.strip()
        with session() as s:
            record = pieces_or_409(room(s, id, actor))
            ai_ready(record)
            documents = cases.room_sources(s, record, question, record.get("documents", []))
            for i, item in enumerate(cases.case_law(s, record, "resumo"), 1):
                documents.append({"id": f"LEX-{i}", "title": item["title"], "status": item["status"],
                                  "content": item["text"], "ref": item["ref"], "origin": item["origin"],
                                  "steps": item["steps"]})
            client = record.get("client") or {}
            facts = {"lado_do_cliente": {"polo": client.get("side"), "parte": client.get("party")} if client.get("side") else None,
                     "quadro_de_argumentos": argslib.quadro(s, record),
                     "alertas_de_citacao": [a["title"] for a in record["alerts"]],
                     "resumos_das_pecas": cases.piece_summaries(s, cases.ordered(s, record))}
            if notelib.for_ai(s, record):
                facts["notas_da_equipe"] = notelib.for_ai(s, record)
            names = cases.mask_names(record)
        only = ai_only(record)

        def events():
            yield json.dumps({"type": "context", "documents": [source_view(d) for d in documents]},
                             ensure_ascii=False) + "\n"
            try:
                result = synthesize(question, today(), documents, facts=facts, words=280, chars=12000,
                                    guidance=cases.GUIDANCE, names=names, purpose="chat da sala", only=only)
                record_calls(actor, result)
                if result["status"] != "generated":
                    raise HTTPException(502, "A IA não respondeu com fontes verificáveis. Reformule a pergunta.")
                cited = set(result["sources"])
                chat_id = "CHT-" + uuid4().hex[:12]
                answer = {"id": chat_id, "answer": result["answer"], "provider": result["provider"],
                          "model": result["model"], "grounding": result["grounding"],
                          "documents": [source_view(d) for d in documents if d["id"] in cited]}
                with session(True) as s:
                    s.put("case_chats", chat_id, process=id, actor=actor, question=question, answer=result["answer"],
                          sources=sorted(cited), date=today())
                yield json.dumps({"type": "answer", "answer": answer}, ensure_ascii=False) + "\n"
            except HTTPException as error:
                yield json.dumps({"type": "error", "message": error.detail}, ensure_ascii=False) + "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/processes/{id}/chats", tags=["Processos"])
    def list_chats(id: str, actor: auth.Actor):
        """Histórico de perguntas e respostas da sala, a mais recente primeiro."""
        with session() as s:
            room(s, id, actor)
            return sorted((c for c in s.all("case_chats") if c["process"] == id),
                          key=lambda c: (c["date"], c["id"]), reverse=True)

    # ---------------------------------------------------------------- tarefas, prazos e notas (fase 4)

    def owner_or_422(record, owner):
        if owner and owner not in record.get("members", []):
            raise tasklib.TaskError(422, "O responsável precisa ser da equipe da sala.")
        return owner

    @app.get("/api/processes/{id}/tasks", tags=["Processos"])
    def list_tasks(id: str, actor: auth.Actor):
        """Tarefas e prazos da sala, do vencimento mais próximo ao mais distante."""
        with session() as s:
            return tasklib.tasks_of(s, room(s, id, actor))

    @app.get("/api/agenda", tags=["Processos"])
    def office_agenda(actor: auth.Actor, mine: bool = Query(False)):
        """Tarefas abertas de todas as salas que o ator vê, por vencimento, com a faixa de cada uma (`counts`).
        `mine=true` mantém só as tarefas em que o ator é o responsável. Não grava nada e não usa IA."""
        with session() as s:
            return tasklib.agenda(s, actor, mine=mine)

    @app.post("/api/processes/{id}/tasks", tags=["Processos"], status_code=201)
    def create_task(id: str, data: TaskIn, actor: auth.Actor):
        """Cria tarefa ou prazo. Com início e quantidade, o vencimento sai da regra do CPC (`computed`)."""
        with session(True) as s:
            record = room(s, id, actor, write=True)
            return tasklib.create(s, record, actor, title=data.title, kind=data.kind, start=data.start, amount=data.amount,
                                  unit=data.unit, owner=owner_or_422(record, data.owner),
                                  origin={"type": data.origin, "ref": data.origin_ref}, status=data.status)

    @app.patch("/api/tasks/{task}", tags=["Processos"])
    def update_task(task: str, data: TaskPatch, actor: auth.Actor):
        """Altera tarefa da sala: título, prazo, responsável ou situação. Mudar o início, a quantidade ou a unidade
        recalcula o vencimento."""
        with session(True) as s:
            row = s.get("case_tasks", task)
            if not row:
                raise HTTPException(404, "Tarefa não encontrada.")
            record = room(s, row["process"], actor, write=True)
            changes = data.model_dump(exclude_unset=True)
            if "owner" in changes:
                owner_or_422(record, changes["owner"])
            return tasklib.update(s, record, {"id": task, **row}, changes, actor)

    @app.delete("/api/tasks/{task}", tags=["Processos"])
    def delete_task(task: str, actor: auth.Actor):
        with session(True) as s:
            row = s.get("case_tasks", task)
            if not row:
                raise HTTPException(404, "Tarefa não encontrada.")
            record = room(s, row["process"], actor, write=True)
            tasklib.remove(s, record, {"id": task, **row}, actor)
            return {"id": task, "removed": True}

    @app.get("/api/processes/{id}/notes", tags=["Processos"])
    def list_notes(id: str, actor: auth.Actor):
        """Notas da equipe na sala. Só as marcadas com `ai` entram nas análises e no chat."""
        with session() as s:
            return notelib.list_for(s, room(s, id, actor))

    @app.post("/api/processes/{id}/notes", tags=["Processos"], status_code=201)
    def create_note(id: str, data: NoteIn, actor: auth.Actor):
        with session(True) as s:
            record = room(s, id, actor, write=True)
            return notelib.create(s, record, actor, text=data.text, document=data.document, section=data.section,
                                  argument=data.argument, ai=data.ai)

    @app.patch("/api/notes/{note}", tags=["Processos"])
    def update_note(note: str, data: NotePatch, actor: auth.Actor):
        """Altera o texto ou o uso pela IA. Só o autor ou quem tem `process:all` edita."""
        with session(True) as s:
            row = s.get("case_notes", note)
            if not row:
                raise HTTPException(404, "Nota não encontrada.")
            record = room(s, row["process"], actor, write=True)
            if not notelib.can_edit(actor, row):
                raise HTTPException(403, "Só o autor da nota ou quem tem acesso a todos os processos pode alterá-la.")
            return notelib.update(s, record, {"id": note, **row}, data.model_dump(exclude_unset=True), actor)

    @app.delete("/api/notes/{note}", tags=["Processos"])
    def delete_note(note: str, actor: auth.Actor):
        with session(True) as s:
            row = s.get("case_notes", note)
            if not row:
                raise HTTPException(404, "Nota não encontrada.")
            record = room(s, row["process"], actor, write=True)
            if not notelib.can_edit(actor, row):
                raise HTTPException(403, "Só o autor da nota ou quem tem acesso a todos os processos pode apagá-la.")
            notelib.remove(s, record, {"id": note, **row}, actor)
            return {"id": note, "removed": True}

    @app.post("/api/processes/{id}/consistency", tags=["Processos"], status_code=202)
    def process_consistency(id: str, actor: auth.Actor):
        """Consistência dos argumentos, como tarefa em segundo plano. Consulte `GET /api/jobs/{id}`."""
        with session() as s:
            record = pieces_or_409(room(s, id, actor, write=True))
            ai_ready(record)
            document = cases.ordered(s, record)[0]
            found = consistency.sources(s, record)
            names = cases.mask_names(record)
        only = ai_only(record)
        key = jobslib.cache_key("consistencia", document["hash"], llm.PROMPT_VERSION, id)

        def work(report):
            report("extraindo argumentos das partes")
            log = []
            result = consistency.run(record, document, found, names=names, log=log, only=only)
            report("gravando o resultado")
            with session(True) as s:
                for telemetry in log:
                    governance.record(s, actor, telemetry)
                cases.save(s, id, consistency=result, consistency_outdated=False)
            return result

        return jobs.submit("consistencia", key, actor, work)

    @app.post("/api/processes/{id}/cnpj", tags=["Processos"])
    def check_cnpj(id: str, actor: auth.Actor):
        """Consulta a situação cadastral (Receita Federal, pela BrasilAPI) das partes com CNPJ válido. Só o CNPJ sai.
        Situação irregular (baixada, inapta, suspensa ou nula) vira alerta na sala."""
        reason = cnpjlib.blocked()
        if reason:
            raise HTTPException(503, reason)
        with session() as s:
            record = room(s, id, actor, write=True)
            targets = sorted({cnpjlib.digits(p.get("cnpj")) for p in record.get("parties") or []
                              if cases.valid_cnpj(cnpjlib.digits(p.get("cnpj")))})
        if not targets:
            raise HTTPException(409, "Nenhuma parte com CNPJ válido nesta sala.")
        checks, failed = {}, []
        for cnpj in targets[:cnpjlib.MAX_PER_REQUEST]:
            try:
                checks[cnpj] = cnpjlib.check_result(cnpjlib.fetch(cnpj), cnpj, today())
            except cnpjlib.CnpjError as error:
                failed.append(f"{cnpj}: {error}")
        if not checks:
            raise HTTPException(502, "; ".join(failed))
        with session(True) as s:
            governance.record(s, actor, {"purpose": "situação cadastral de parte (CNPJ)", "prompt_version": "brasilapi",
                                         "sha256": governance.digest(sorted(checks)), "bytes": sum(len(c) for c in checks),
                                         "documents": [id], "masked": 0,
                                         "attempts": [{"provider": "brasilapi", "status": "ok", "latency_ms": 0}],
                                         "provider": "brasilapi", "model": "BrasilAPI", "status": "ok", "latency_ms": 0})
            current = s.get("processes", id)
            cases.save(s, id, cnpj_checks={**(current.get("cnpj_checks") or {}), **checks})
            cases.refresh(s, id, changed=False)
            s.audit("Situação cadastral consultada", id, actor, f"{len(checks)} CNPJ(s) · {len(failed)} falha(s)")
            result = process_detail(s, s.get("processes", id))
        return {**result, "cnpj_failed": failed}

    @app.post("/api/processes/{id}/datajud", tags=["Processos"])
    def sync_datajud(id: str, actor: auth.Actor):
        """Consulta o DataJud pelo número CNJ e registra movimentos novos como alerta."""
        reason = datajud.blocked()
        if reason:
            raise HTTPException(503, reason)
        with session() as s:
            record = room(s, id, actor, write=True)
            if not record.get("number"):
                raise HTTPException(409, "O processo não tem número CNJ identificado.")
            court = record.get("court")
        try:
            body = datajud.fetch(record["number"], court, datajud.api_key())
        except datajud.DataJudError as error:
            raise HTTPException(502, str(error)) from error
        with session(True) as s:
            log = {"purpose": "monitor DataJud", "prompt_version": "datajud", "sha256": governance.digest([record["number"]]),
                   "bytes": len(record["number"]), "documents": list(record.get("documents", [])), "masked": 0,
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
            cases.save(s, id, movements=moves, alerts=alerts,
                       datajud={"checked": today(), "total": len(moves), "new": fresh})
            s.audit("Movimentos consultados no DataJud", id, actor, f"{len(moves)} movimentos · {len(fresh)} novos")
            if fresh:
                announce(s, f"Processo {current.get('number')}: {len(fresh)} movimentação(ões) nova(s) no DataJud.")
            # Intimações, publicações e citações novas viram propostas de prazo; avisos de vencimento são reavaliados.
            tasklib.from_movements(s, s.get("processes", id), fresh)
            tasklib.soon_all(s, s.get("processes", id))
            result = process_detail(s, s.get("processes", id))
        deliver()
        return result

    # ---------------------------------------------------------------- mapa de argumentos (fase 2)

    @app.get("/api/processes/{id}/arguments", tags=["Processos"])
    def list_arguments(id: str, actor: auth.Actor):
        """Teses da sala, com `status` e `law` (situação das citações) calculados agora."""
        with session() as s:
            return argslib.view(s, room(s, id, actor))

    @app.get("/api/processes/{id}/board", tags=["Processos"])
    def process_board(id: str, actor: auth.Actor):
        """Quadro da sala: teses por polo, propostas e, com lado do cliente, as colunas a favor, contra, sem
        resposta e em disputa."""
        with session() as s:
            return argslib.board(s, room(s, id, actor))

    @app.get("/api/processes/{id}/board.docx", tags=["Processos"])
    def process_board_docx(id: str, actor: auth.Actor):
        """Quadro de teses em DOCX, lido de `argslib.board` (a mesma fonte de /board): não chama IA nem rede. Sala sem
        acesso: 404. Propostas não confirmadas ficam de fora."""
        with session() as s:
            record = room(s, id, actor)
            board = argslib.board(s, record)
            titles = {doc["id"]: doc["title"] for doc in cases.ordered(s, record)}
        body = exports.theses_board(record, board, titles, today())
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="quadro-{id}.docx"'})

    @app.get("/api/processes/{id}/relatorio.docx", tags=["Processos"])
    def process_report_docx(id: str, actor: auth.Actor):
        """Relatório da sala em DOCX: ficha, situação, prazos abertos e pendências, lidos de `processes.situation`,
        `processes.pendencias` e `tasks.tasks_of`. Não chama IA nem rede. Sala sem acesso ou inexistente: 404."""
        with session() as s:
            record = room(s, id, actor)
            situated = cases.situation(s, record)
            pendings = cases.pendencias(s, record)
            tasks = tasklib.tasks_of(s, record)
        names = {member: info[0] for member, info in ROLES.items()}
        body = exports.room_report(record, situated, pendings, tasks, names, today())
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="relatorio-{id}.docx"'})

    @app.post("/api/processes/{id}/arguments", tags=["Processos"], status_code=201)
    def create_argument(id: str, data: ArgumentIn, actor: auth.Actor):
        """Tese cadastrada à mão. Já nasce confirmada e entra no grafo."""
        with session(True) as s:
            record = room(s, id, actor, write=True)
            arg = argslib.manual(s, record, {**data.model_dump(), "actor": actor})
            argslib.sync_graph(s, record)
            return argslib.one(s, record, arg["id"])

    @app.post("/api/processes/{id}/arguments/confirm", tags=["Processos"])
    def confirm_arguments(id: str, data: ConfirmIn, actor: auth.Actor):
        """Confirma propostas em lote. Só as confirmadas entram no grafo."""
        with session(True) as s:
            record = room(s, id, actor, write=True)
            done = argslib.confirm(s, record, data.ids)
            argslib.sync_graph(s, record)
            return {"confirmed": done, "board": argslib.board(s, record)}

    @app.post("/api/processes/{id}/documents/{doc}/arguments/extract", tags=["Processos"], status_code=202)
    def extract_arguments(id: str, doc: str, actor: auth.Actor):
        """Propostas de teses (peça de polo) ou de decisão (peça de juízo), como tarefa em segundo plano.
        Propostas não entram no grafo até serem confirmadas."""
        with session() as s:
            record = room(s, id, actor, write=True)
            if doc not in record.get("documents", []):
                raise HTTPException(404, "Peça não encontrada nesta sala.")
            document = s.get("documents", doc)
            side = cases.meta(document).get("side")
            if side not in (*argslib.PARTY_SIDES, argslib.JUDGE):
                raise HTTPException(422, "Só peças de polo ou do juízo têm teses ou decisões para extrair.")
            ai_ready(record)
            opposing = argslib.inputs_for(s, record, side)
            piece = cases.meta(document).get("piece")
            names = cases.mask_names(record)
            key = jobslib.cache_key("teses", document["hash"], llm.PROMPT_VERSION, id,
                                    ",".join(sorted(t["id"] for t in opposing)))
        only = ai_only(record)

        def work(report):
            report("lendo a peça")
            log = []
            outcome = argslib.run_extraction(document, side, piece, opposing, names=names, log=log, only=only)
            report("gravando propostas")
            with session(True) as s:
                for telemetry in log:
                    governance.record(s, actor, telemetry)
                return argslib.store_proposals(s, s.get("processes", id), document, side, outcome, actor)

        return jobs.submit("teses", key, actor, work)

    @app.patch("/api/arguments/{arg}", tags=["Processos"])
    def edit_argument(arg: str, data: ArgumentPatch, actor: auth.Actor):
        """Altera a tese: texto, tipo, premissas, provas, rebates, confirmação, status manual ou decisão.
        `accept_ruling=true` aceita a proposta de decisão da IA."""
        with session(True) as s:
            current = s.get("arguments", arg)
            if not current:
                raise HTTPException(404, "Tese não encontrada.")
            record = room(s, current["process"], actor, write=True)
            argslib.patch(s, record, current, data.model_dump(exclude_unset=True))
            argslib.sync_graph(s, record)
            return argslib.one(s, record, arg)

    @app.delete("/api/arguments/{arg}", tags=["Processos"])
    def remove_argument(arg: str, actor: auth.Actor):
        """Apaga a tese, o nó e as arestas dela, e tira o ID dos rebates das outras."""
        with session(True) as s:
            current = s.get("arguments", arg)
            if not current:
                raise HTTPException(404, "Tese não encontrada.")
            record = room(s, current["process"], actor, write=True)
            argslib.forget(s, arg)
            argslib.sync_graph(s, record)
            return {"id": arg, "removed": True}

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
    def get_graph(actor: auth.Actor, root: str | None = None, depth: int = Query(1, ge=0, le=6),
                  relation: str | None = None, current: bool = False, target: str | None = None,
                  limit: int = Query(40, ge=1, le=200)):
        """Vizinhança no grafo. Salas que o ator não vê (e suas peças e argumentos) não entram no resultado."""
        with session() as s:
            return graph(s, root, depth, relation, current, target, corpus=corpus, limit=limit,
                         hide=cases.hidden_nodes(s, actor))

    @app.get("/api/graph/search", tags=["Conhecimento"])
    def graph_search(actor: auth.Actor, q: str = Query(..., min_length=1), limit: int = Query(12, ge=1, le=50)):
        needle = normalize(q.strip())
        with session() as s:
            hidden = cases.hidden_nodes(s, actor)
            local = [n for n in s.all("entities")
                     if n["id"] not in hidden and needle in normalize(n["id"] + " " + n["label"])][:limit]
        seen = {n["id"] for n in local}
        found = [n for n in corpus.search(q, limit) if n["id"] not in seen] if corpus.available else []
        return (local + found)[:limit]

    @app.get("/api/graph/entities/{id}", tags=["Conhecimento"])
    def entity(id: str, actor: auth.Actor):
        with session() as s:
            if id in cases.hidden_nodes(s, actor):
                raise HTTPException(404, f"Registro indisponível: {id}")
            item = s.get("entities", id) or corpus.get(id)
        if not item:
            raise HTTPException(404, f"Registro indisponível: {id}")
        return item

    @app.get("/api/graph/entities/{id}/neighbors", tags=["Conhecimento"])
    def neighbors(id: str, actor: auth.Actor, depth: int = Query(1, ge=1, le=6), relation: str | None = None,
                  current: bool = False, limit: int = Query(40, ge=1, le=200)):
        return get_graph(actor, id, depth, relation, current, None, limit)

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

    def prepare_query(data, actor):
        task = data.task.strip()
        if not task:
            raise HTTPException(422, "Informe uma pergunta.")
        ai_ready()
        with session() as s:
            contract = context_contract(s, data)
            documents = generation_documents(s, task, contract)
            # As consultas à IA também não usam salas que o ator não vê: elas são fontes e entram no contexto.
            network = graph(s, contract, 3, hide=cases.hidden_nodes(s, actor))
            documents += legal_sources(s, task, contract, network) + process_sources(s, task, contract, network,
                                                                                    actor=actor)
            names = process_names(s)
            # Fonte de sala em segredo de justiça: a consulta só pode seguir para o modelo local.
            secret_rooms = {p["id"] for p in s.all("processes") if p.get("secret")}
            sensitive = any(cases.meta(s.get("documents", d["id"]) or {}).get("process") in secret_rooms
                            for d in documents if d["id"].startswith("DOC-PROC-"))
        if sensitive:
            ai_ready({"secret": True})
        only = {"local"} if sensitive else None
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
        return task, contract, documents, sources, nodes.get(contract, contract), names, only

    def generate_query(task, contract, documents, sources, names, actor, only=None):
        result = synthesize(task, today(), documents, names=names, purpose="consulta contextual", only=only)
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
        task, contract, documents, sources, _, names, only = prepare_query(data, actor)
        return generate_query(task, contract, documents, sources, names, actor, only)

    @app.post("/api/context/query/stream", tags=["Contexto"])
    def stream_query(data: ContextRequest, actor: auth.Actor):
        task, contract, documents, sources, label, names, only = prepare_query(data, actor)
        masked_payload, _ = governance.mask_payload(context_payload(task, today(), documents), names)

        def events():
            yield json.dumps({"type": "context", "label": label, "documents": sources,
                              "payload": masked_payload}) + "\n"
            try:
                answer = generate_query(task, contract, documents, sources, names, actor, only)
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
    mode: str = Field(default="resumo", pattern=r"^(resumo|criticos|legais|acusacao|defesa|contratos|providencias|"
                                                r"favor_cliente|favor_adversario|responder|audiencia)$")


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="tarefa", pattern=r"^(prazo|tarefa)$")
    start: str | None = Field(default=None, max_length=10)
    amount: int | None = Field(default=None, ge=1, le=3650)
    unit: str | None = Field(default=None, max_length=20)
    owner: str | None = Field(default=None, max_length=60)
    origin: str = Field(default="manual", pattern=r"^(manual|argumento)$")
    origin_ref: str | None = Field(default=None, max_length=80)
    status: str = Field(default="aberta", pattern=r"^(aberta|proposta)$")


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    kind: str | None = Field(default=None, pattern=r"^(prazo|tarefa)$")
    start: str | None = Field(default=None, max_length=10)
    amount: int | None = Field(default=None, ge=1, le=3650)
    unit: str | None = Field(default=None, max_length=20)
    owner: str | None = Field(default=None, max_length=60)
    status: str | None = Field(default=None, pattern=r"^(proposta|aberta|concluída|cancelada)$")


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    document: str | None = Field(default=None, max_length=80)
    section: str | None = Field(default=None, max_length=200)
    argument: str | None = Field(default=None, max_length=80)
    ai: bool = False


class NotePatch(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    ai: bool | None = None


class AnalysisIn(BaseModel):
    mode: str = Field(default="resumo", max_length=30)
    scope: str = Field(default="todas", max_length=30)
    documents: list[str] | None = Field(default=None, max_length=50)


class HearingPrepIn(BaseModel):
    theses: list[str] = Field(default_factory=list, max_length=50)
    # Tese em rascunho (fase 4): de 1 a 400 caracteres depois de tirar os espaços; a checagem é em `hearing.draft_text`.
    rascunho: str | None = None


class HearingTrainIn(BaseModel):
    tese: str = Field(max_length=80)
    pergunta: int = Field(ge=0)
    resposta: str = Field(max_length=1500)


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=1500)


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


class PartyIn(BaseModel):
    id: str | None = Field(default=None, max_length=20)
    name: str = Field(min_length=3, max_length=160)
    side: Literal["Polo ativo", "Polo passivo"]
    role: str | None = Field(default=None, max_length=40)
    doc: str | None = Field(default=None, max_length=30)
    client: bool = False
    counsel: str | None = Field(default=None, max_length=160)


class ProfileIn(BaseModel):
    """Ficha do processo. Campo enviado como null é limpo; campo ausente fica como está."""
    area: str | None = Field(default=None, max_length=20)
    phase: str | None = Field(default=None, max_length=40)
    court_unit: str | None = Field(default=None, max_length=200)
    classe: str | None = Field(default=None, max_length=200)
    subjects: list[str] | None = Field(default=None, max_length=10)
    filed: str | None = Field(default=None, max_length=10)
    value: float | None = Field(default=None, ge=0)
    objective: str | None = Field(default=None, max_length=1000)
    objective_ai: bool | None = None
    risk: str | None = Field(default=None, max_length=20)
    provision: float | None = Field(default=None, ge=0)
    contracts: list[str] | None = Field(default=None, max_length=10)
    owner: str | None = Field(default=None, max_length=60)
    no_deadline: bool | None = None
    sources: dict[str, Literal["informado", "datajud"]] | None = None


class DeadlineIn(BaseModel):
    """Prazo cadastrado junto com a sala. Sem início, a tarefa fica sem vencimento calculado."""
    title: str = Field(default="Prazo", min_length=1, max_length=200)
    start: str | None = Field(default=None, max_length=10)
    amount: int | None = Field(default=None, ge=1, le=3650)
    unit: str | None = Field(default="dias úteis", max_length=20)
    owner: str | None = Field(default=None, max_length=60)


class RoomIn(BaseModel):
    number: str | None = Field(default=None, max_length=40)
    title: str | None = Field(default=None, max_length=160)
    client_side: str | None = None
    client_party: str | None = Field(default=None, max_length=160)
    secret: bool = False
    parties: list[PartyIn] | None = Field(default=None, max_length=20)
    profile: ProfileIn | None = None
    members: list[str] | None = Field(default=None, max_length=20)
    deadline: DeadlineIn | None = None


class RoomPatch(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    client_side: str | None = None
    client_party: str | None = Field(default=None, max_length=160)
    secret: bool | None = None
    profile: ProfileIn | None = None


class PieceIn(BaseModel):
    piece: str | None = Field(default=None, max_length=60)
    side: str | None = Field(default=None, max_length=20)
    filed: str | None = Field(default=None, max_length=10)
    reviewed: bool | None = None


class PartiesIn(BaseModel):
    parties: list[PartyIn] = Field(max_length=20)


class LookupIn(BaseModel):
    number: str = Field(max_length=40)


class MembersIn(BaseModel):
    members: list[str] = Field(max_length=20)


class ArgumentIn(BaseModel):
    document: str = Field(max_length=80)
    section: str = Field(max_length=300)
    side: str | None = Field(default=None, max_length=20)
    kind: str = Field(default="fato", max_length=20)
    text: str = Field(max_length=400)
    premises: list[str] = Field(default_factory=list, max_length=6)
    rebuts: list[str] = Field(default_factory=list, max_length=30)
    evidence: list[dict] = Field(default_factory=list, max_length=10)


class ArgumentPatch(BaseModel):
    text: str | None = Field(default=None, max_length=400)
    kind: str | None = Field(default=None, max_length=20)
    premises: list[str] | None = Field(default=None, max_length=6)
    evidence: list[dict] | None = Field(default=None, max_length=10)
    rebuts: list[str] | None = Field(default=None, max_length=30)
    confirmed: bool | None = None
    override: str | None = Field(default=None, max_length=30)
    ruled: dict | None = None
    accept_ruling: bool = False


class ConfirmIn(BaseModel):
    ids: list[str] = Field(max_length=200)


class DraftIn(BaseModel):
    label: str = Field(min_length=2, max_length=20)
    rules: list[RuleIn] = Field(min_length=1, max_length=40)


app = create_app()
