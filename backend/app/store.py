import hashlib
import json
import os
import re
from pathlib import Path
import unicodedata
from collections import Counter

from pydantic import BaseModel
from sqlalchemy import JSON, Column, MetaData, String, Table, create_engine, delete, select
from sqlalchemy.dialects.sqlite import insert

ROOT = Path(__file__).resolve().parents[2]
DATE = "2026-12-05"
TABLES = """sources documents document_sections entities relationships suppliers contracts
contract_versions clauses policies policy_versions rules exceptions approvals reviews findings
evidences decisions audit_events simulation_state evaluations impact_tasks search_index""".split()
metadata = MetaData()
tables = {name: Table(name, metadata, Column("id", String, primary_key=True),
                      Column("data", JSON, nullable=False)) for name in TABLES}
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
        seq = len(self.all("audit_events")) + 1
        return self.put("audit_events", f"EVT-{seq:06}", type=type, entity=entity, actor=actor,
                        date=DATE, detail=detail)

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
        self.audit("Documento ingerido", id, detail=doc["title"])
        if found:
            self.audit("Entidades extraídas", id, detail=", ".join(found))
        return doc

    def clear(self):
        for table in tables.values():
            self.db.execute(delete(table))

