import hashlib
import json
import os
import re
from pathlib import Path
import unicodedata
from collections import Counter

from pydantic import BaseModel, Field
from sqlalchemy import JSON, Column, LargeBinary, MetaData, String, Table, create_engine, delete, select
from sqlalchemy.dialects.sqlite import insert

from .graph_provenance import Mention, entity_mentions

ROOT = Path(__file__).resolve().parents[2]
DATE = "2026-12-05"
TABLES = """sources documents document_sections entities relationships suppliers contracts
contract_versions clauses policies policy_versions rules exceptions approvals reviews findings
evidences decisions audit_events simulation_state evaluations impact_tasks search_index""".split()
metadata = MetaData()
tables = {name: Table(name, metadata, Column("id", String, primary_key=True),
                      Column("data", JSON, nullable=False)) for name in TABLES}
originals = Table("document_originals", metadata, Column("id", String, primary_key=True),
                  Column("sha256", String(64), nullable=False, unique=True),
                  Column("payload", LargeBinary, nullable=False))
engine = create_engine("sqlite:///" + os.getenv("LEXGRAPH_DB", str(ROOT / "data/lexgraph.sqlite")))
TYPES = """Organization Department Person Supplier Contract ContractVersion Clause Policy PolicyVersion
Rule LegalNorm Document Evidence Approval Exception Risk Obligation Review Decision Conversation Email""".split()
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
}
ROLES = {
    "mariana": ("Mariana Costa", "Jurídico"),
    "ricardo": ("Ricardo Almeida", "Diretoria jurídica"),
    "beatriz": ("Beatriz Santos", "Privacidade"),
    "felipe": ("Felipe Martins", "Compras"),
    "camila": ("Camila Rocha", "Segurança"),
    "andre": ("André Lima", "Financeiro"),
}
MAIN = "CTR-2026-042"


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
    page: int | None = None
    mentions: list[Mention] = Field(default_factory=list)
    date: str = DATE
    start: str | None = None
    end: str | None = None
    method: str = "fixture"


class Store:
    def __init__(self, connection):
        self.db = connection

    def put(self, table, id, **data):
        query = insert(tables[table]).values(id=id, data={"id": id, **data})
        self.db.execute(query.on_conflict_do_update(index_elements=["id"], set_={"data": query.excluded.data}))
        return {"id": id, **data}

    def all(self, table):
        return list(self.db.scalars(select(tables[table].c.data).order_by(tables[table].c.id)))

    def get(self, table, id):
        column = tables[table].c
        return self.db.scalar(select(column.data).where(column.id == id))

    def original(self, document):
        return self.db.scalar(select(originals.c.payload).where(originals.c.id == document))

    def document_by_original_hash(self, sha256):
        document = self.db.scalar(select(originals.c.id).where(originals.c.sha256 == sha256))
        return self.get("documents", document) if document else None

    def save_original(self, document, sha256, payload):
        self.db.execute(originals.insert().values(id=document, sha256=sha256, payload=payload))

    def node(self, id, type, label, **properties):
        if type not in TYPES:
            raise ValueError(f"Tipo desconhecido: {type}")
        return self.put("entities", id, type=type, label=label, **properties)

    def edge(self, source, target, kind, document=None, section=None, *, mentions=None, **properties):
        a, b = RELATIONS[kind]
        source_node = self.get("entities", source)
        target_node = self.get("entities", target)
        for id, node, expected in [(source, source_node, a), (target, target_node, b)]:
            if not node or expected not in ("*", node["type"]):
                raise ValueError(f"{kind}: {id} deve ser {expected}")
        doc = self.get("documents", document) if document else None
        pages = doc.get("section_pages", {}) if doc else {}
        if doc and kind == "DOCUMENT_MENTIONS" and mentions is None:
            mentions = entity_mentions([target_node], doc["sections"], pages).get(target)
        if doc and section is None:
            section = mentions[0].section if mentions else next(iter(doc["sections"]), None)
        edge = Relationship(id=f"{source}/{kind}/{target}", source=source, target=target,
                            type=kind, document=document, section=section,
                            excerpt=doc["sections"].get(section) if doc else None,
                            page=pages.get(section), mentions=mentions or [], **properties)
        return self.put("relationships", **edge.model_dump())

    def audit(self, type, entity, actor="sistema", detail=""):
        seq = len(self.all("audit_events")) + 1
        return self.put("audit_events", f"EVT-{seq:06}", type=type, entity=entity, actor=actor,
                        date=DATE, detail=detail)

    def ingest(self, id, sections, content=None, method="fixture", **data):
        content = content if content is not None else "\n\n".join(f"{k} — {v}" for k, v in sections.items())
        doc = self.put("documents", id, **data, sections=sections, content=content,
                       hash=hashlib.sha256(content.encode()).hexdigest())
        self.put("search_index", id, tokens=dict(Counter(tokens(doc["title"] + " " + content))))
        self.node(id, "Document", doc["title"], document=id)
        pages = doc.get("section_pages", {})
        for key, value in sections.items():
            self.put("document_sections", f"{id}:{key}", document=id, section=key, text=value,
                     page=pages.get(key))
        found = entity_mentions(self.all("entities"), sections, pages)
        for entity, mentions in found.items():
            self.edge(id, entity, "DOCUMENT_MENTIONS", id, mentions=mentions, method=method)
        self.audit("Documento ingerido", id, detail=doc["title"])
        if found:
            self.audit("Entidades extraídas", id, detail=", ".join(found))
        return doc

    def clear(self):
        self.db.execute(delete(originals))
        for table in tables.values():
            self.db.execute(delete(table))

