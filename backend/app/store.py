import hashlib
import os
import re
from collections import Counter
from datetime import date
import unicodedata

from pydantic import BaseModel, Field
from sqlalchemy import JSON, Column, MetaData, String, Table, create_engine, delete, func, select
from sqlalchemy.dialects.sqlite import insert

from .config import ROOT, setting

TABLES = """sources documents document_sections entities relationships suppliers contracts
contract_versions clauses policies policy_versions rules exceptions approvals reviews findings
evidences decisions audit_events simulation_state evaluations impact_tasks search_index processes
extractions jobs transmissions llm_calls delegations notifications
arguments digests case_analyses case_chats case_tasks case_notes hearing_simulations""".split()
# Registros de rastreabilidade: sobrevivem ao reset da demonstração.
LOG_TABLES = ("transmissions", "llm_calls", "jobs")
metadata = MetaData()
tables = {name: Table(name, metadata, Column("id", String, primary_key=True),
                      Column("data", JSON, nullable=False)) for name in TABLES}
engine = create_engine("sqlite:///" + os.getenv("LEXGRAPH_DB", str(ROOT / "data/lexgraph.sqlite")),
                       connect_args={"check_same_thread": False})
# Consultas por origem, destino e tipo sem varrer a tabela inteira (SQLite, índices sobre o JSON).
INDEXES = {
    "ix_relationships_source": ("relationships", "json_extract(data, '$.source')"),
    "ix_relationships_target": ("relationships", "json_extract(data, '$.target')"),
    "ix_relationships_type": ("relationships", "json_extract(data, '$.type')"),
    "ix_documents_status": ("documents", "json_extract(data, '$.status')"),
}
TYPES = """Organization Department Person Supplier Contract ContractVersion Clause Policy PolicyVersion
Rule LegalNorm Document Evidence Approval Exception Risk Obligation Review Decision Conversation Email
LegalCase Argument""".split()
RELATIONS = {
    "CONTRACT_HAS_CLAUSE": ("Contract", "Clause"),
    "CONTRACT_HAS_VERSION": ("Contract", "ContractVersion"),
    "CONTRACT_WITH_SUPPLIER": ("Contract", "Supplier"),
    "CONTRACT_REQUESTED_BY": ("Contract", "Person"),
    "CONTRACT_GOVERNED_BY": ("Contract", "PolicyVersion"),
    "POLICY_HAS_VERSION": ("Policy", "PolicyVersion"),
    "POLICY_HAS_RULE": ("PolicyVersion", "Rule"),
    "POLICY_SUPERSEDES": ("PolicyVersion", "PolicyVersion"),
    "RULE_APPLIES_TO": ("Rule", "Contract"),
    "CLAUSE_VIOLATES_RULE": ("Clause", "Rule"),
    "CLAUSE_SATISFIES_RULE": ("Clause", "Rule"),
    "DOCUMENT_MENTIONS": ("Document", "*"),
    "DOCUMENT_SUPPORTS": ("Document", "*"),
    "EXCEPTION_APPROVED_BY": ("Exception", "Person"),
    "EXCEPTION_APPLIES_TO": ("Exception", "Contract"),
    "APPROVAL_REQUIRED_FROM": ("Obligation", "Department"),
    "DECISION_BASED_ON": ("Decision", "*"),
    "CONTRACT_REQUIRES_OBLIGATION": ("Contract", "Obligation"),
    "CONTRACT_SUBJECT_TO_NORM": ("Contract", "LegalNorm"),
    "REVIEW_IDENTIFIES_RISK": ("Review", "Risk"),
    "RISK_SUPPORTED_BY_EVIDENCE": ("Risk", "Evidence"),
    "VERSION_HAS_CLAUSE": ("ContractVersion", "Clause"),
    "EXCEPTION_AUTHORIZES_RULE": ("Exception", "Rule"),
    "APPROVAL_APPLIES_TO": ("Approval", "Contract"),
    "APPROVAL_RECORDED_BY": ("Approval", "Person"),
    "PERSON_IN_DEPARTMENT": ("Person", "Department"),
    "ORGANIZATION_HAS_DEPARTMENT": ("Organization", "Department"),
    "CONTRACT_HAS_REVIEW": ("Contract", "Review"),
    "DOCUMENT_CITES_NORM": ("Document", "LegalNorm"),
    "NORM_FULL_TEXT": ("LegalNorm", "LegalNorm"),
    # Relações do acervo normativo (data/leis.duckdb), consultadas sob demanda.
    "NORM_CITES_NORM": ("LegalNorm", "LegalNorm"),
    "NORM_AMENDS_NORM": ("LegalNorm", "LegalNorm"),
    "NORM_REVOKES_NORM": ("LegalNorm", "LegalNorm"),
    # Fundamento legal das regras internas (dispositivo indicado em `section`).
    "RULE_BASED_ON_NORM": ("Rule", "LegalNorm"),
    # Processos judiciais anexados.
    "CASE_CITES_NORM": ("LegalCase", "LegalNorm"),
    "CASE_CITES_PRECEDENT": ("LegalCase", "LegalNorm"),
    "CASE_INVOLVES_PARTY": ("LegalCase", "*"),
    "CASE_RELATES_TO_CONTRACT": ("LegalCase", "Contract"),
    # Peças da sala (substitui DOCUMENT_SUPPORTS peça→processo nas salas novas e migradas).
    "CASE_HAS_DOCUMENT": ("LegalCase", "Document"),
    # Mapa de argumentos da sala (fase 2): só teses confirmadas entram no grafo.
    "CASE_HAS_ARGUMENT": ("LegalCase", "Argument"),
    "ARGUMENT_IN_DOCUMENT": ("Argument", "Document"),
    "ARGUMENT_REBUTS_ARGUMENT": ("Argument", "Argument"),
    "ARGUMENT_BASED_ON_NORM": ("Argument", "LegalNorm"),
    "ARGUMENT_SUPPORTED_BY": ("Argument", "Document"),
    "DECISION_RULES_ON": ("Document", "Argument"),
}
# Perfis simulados: nome, departamento e permissões (ver `permissions.py`).
ROLES = {
    "mariana": ("Mariana Costa", "Jurídico"),
    "ricardo": ("Ricardo Almeida", "Diretoria jurídica"),
    "beatriz": ("Beatriz Santos", "Privacidade"),
    "felipe": ("Felipe Martins", "Compras"),
    "camila": ("Camila Rocha", "Segurança"),
    "andre": ("André Lima", "Financeiro"),
}
MAIN = "CTR-2026-042"


def today():
    """Data de referência do sistema. `LEXGRAPH_DATE` (ou `.env`) fixa a data do cenário e dos testes;
    sem ela vale a data do dia."""
    return setting("LEXGRAPH_DATE") or date.today().isoformat()


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def tokens(text):
    return re.findall(r"[a-z0-9]+", normalize(text))


class Relationship(BaseModel):
    id: str
    source: str
    target: str
    type: str
    document: str | None = None
    section: str | None = None
    excerpt: str | None = None
    date: str = Field(default_factory=today)
    start: str | None = None
    end: str | None = None
    method: str = "fixture"


class Store:
    def __init__(self, connection, corpus=None):
        self.db = connection
        self.corpus = corpus if corpus is not None and corpus.available else None

    def put(self, table, id, **data):
        query = insert(tables[table]).values(id=id, data={"id": id, **data})
        self.db.execute(query.on_conflict_do_update(index_elements=["id"], set_={"data": query.excluded.data}))
        return {"id": id, **data}

    def all(self, table):
        return list(self.db.scalars(select(tables[table].c.data).order_by(tables[table].c.id)))

    def count(self, table):
        return self.db.scalar(select(func.count()).select_from(tables[table]))

    def get(self, table, id):
        column = tables[table].c
        return self.db.scalar(select(column.data).where(column.id == id))

    def node(self, id, type, label, **properties):
        if type not in TYPES:
            raise ValueError(f"Tipo desconhecido: {type}")
        return self.put("entities", id, type=type, label=label, **properties)

    def edge(self, source, target, kind, document=None, section=None, **properties):
        a, b = RELATIONS[kind]
        for id, expected in [(source, a), (target, b)]:
            node = self.get("entities", id)
            if not node or expected not in ("*", node["type"]):
                raise ValueError(f"{kind}: {id} deve ser {expected}")
        doc = self.get("documents", document) if document else None
        if doc and section is None:
            section = next(iter(doc["sections"]), None)
        edge = Relationship(id=f"{source}/{kind}/{target}", source=source, target=target,
                            type=kind, document=document, section=section,
                            excerpt=doc["sections"].get(section) if doc else None, **properties)
        return self.put("relationships", **edge.model_dump())

    def audit(self, type, entity, actor="sistema", detail=""):
        seq = self.count("audit_events") + 1
        return self.put("audit_events", f"EVT-{seq:06}", type=type, entity=entity, actor=actor,
                        date=today(), detail=detail)

    def ingest(self, id, sections, content=None, method="fixture", **data):
        content = content if content is not None else "\n\n".join(f"{k} — {v}" for k, v in sections.items())
        doc = self.put("documents", id, **data, sections=sections, content=content,
                       hash=hashlib.sha256(content.encode()).hexdigest())
        self.put("search_index", id, tokens=dict(Counter(tokens(doc["title"] + " " + content))))
        self.node(id, "Document", doc["title"], document=id)
        for key, value in sections.items():
            self.put("document_sections", f"{id}:{key}", document=id, section=key, text=value)
        found = []
        for node in self.all("entities"):
            if node["type"] not in ("Supplier", "Contract", "Person"):
                continue
            aliases = [node["label"]] if node["type"] == "Person" else [node["id"], node["label"]]
            matching = next((section for section, value in sections.items()
                             if any(alias.casefold() in value.casefold() for alias in aliases)), None)
            if matching:
                self.edge(id, node["id"], "DOCUMENT_MENTIONS", id, matching, method=method)
                found.append(node["id"])
        norms = []
        if self.corpus:
            # Uma única consulta ao acervo resolve as citações de todas as seções.
            refs = {section: self.corpus.refs(f"{section}\n{value}") for section, value in sections.items()}
            resolved = self.corpus.resolve(ref for cited in refs.values() for ref in cited)
            for section, cited in refs.items():
                for norm in (resolved[ref] for ref in cited if ref in resolved):
                    if norm not in norms and self.norm(norm):
                        self.edge(id, norm, "DOCUMENT_CITES_NORM", id, section, method=method)
                        norms.append(norm)
        self.audit("Documento ingerido", id, detail=doc["title"])
        if found:
            self.audit("Entidades extraídas", id, detail=", ".join(found))
        if norms:
            self.audit("Normas vinculadas", id, detail=", ".join(norms))
        return doc

    def norm(self, id):
        """Registra no grafo da demonstração uma norma do acervo, para ligá-la a entidades locais."""
        item = self.corpus.get(id) if self.corpus else None
        if not item:
            return None
        keep = ("tipo", "esfera", "juris", "data", "ementa", "situacao", "fonte", "urn", "revogada",
                "tribunal", "in_degree", "out_degree")
        return self.node(id, "LegalNorm", item["label"], document=id, corpus=True,
                         **{k: item[k] for k in keep if k in item})

    def clear(self):
        for name, table in tables.items():
            if name not in LOG_TABLES:
                self.db.execute(delete(table))

    def drop(self, table, id):
        self.db.execute(delete(tables[table]).where(tables[table].c.id == id))

    def drop_document(self, id):
        """Remove o documento, suas seções, o índice e as relações que ele originou. Entidades compartilhadas ficam."""
        for section in self.all("document_sections"):
            if section["document"] == id:
                self.drop("document_sections", f"{id}:{section['section']}")
        for edge in self.all("relationships"):
            if id in (edge["source"], edge["target"], edge.get("document")):
                self.drop("relationships", edge["id"])
        self.drop("search_index", id)
        self.drop("entities", id)
        self.drop("documents", id)

    def referenced(self, id):
        """Verdadeiro se decisão, exceção, aprovação ou versão contratual cita o documento."""
        return any(row.get("document") == id for table in ("decisions", "exceptions", "approvals",
                                                           "contract_versions", "clauses")
                   for row in self.all(table))


def create_indexes(connection):
    for name, (table, expression) in INDEXES.items():
        connection.exec_driver_sql(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({expression})")
