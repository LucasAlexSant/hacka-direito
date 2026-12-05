import json

from .legal import link_basis
from .store import today, MAIN, ROOT, ROLES

SOURCES = [
    ("sp", "SharePoint", "SP", "#665aff", "Políticas e modelos"),
    ("out", "Outlook", "OL", "#4498fa", "E-mails e aprovações"),
    ("teams", "Teams", "TM", "#a182ff", "Conversas internas"),
    ("cms", "Contract Management System", "CM", "#46cdb5", "Contratos e aditivos"),
    ("law", "Base normativa", "BN", "#e7ae5d", "Referências legislativas"),
    ("buy", "Compras", "CP", "#5ba7d2", "Solicitações internas"),
    ("upload", "Upload jurídico", "UJ", "#aab5c9", "Documentos recebidos pelo jurídico"),
]
CONTRACTS = [
    ("CTR-2024-017", "DataCloud", "DOC-006", "encerrado", 800000, 20, 12),
    (MAIN, "DataCloud", "DOC-010", "em revisão", 2000000, 20, 24),
    ("CTR-2026-031", "CloudBridge", "DOC-012", "assinado", 650000, 9, 12),
    ("CTR-2026-038", "SecureNet", "DOC-013", "em revisão", 650000, 10, 12),
    ("CTR-2026-039", "InfraTech", "DOC-014", "assinado", 650000, 7, 12),
    ("CTR-2026-040", "NovaStack", "DOC-015", "assinado", 650000, 12, 12),
]
RULES = [
    ("Multa contratual", "penalty", "max", 10, None, "alta", "Diretoria jurídica", "4.2", "4"),
    ("Aprovação financeira", "finance", "approval", True, "value", "alta", "Financeiro", "4.1", "10"),
    ("Anexo de proteção de dados", "annex", "eq", True, "personal", "alta", "Privacidade", "2.1", "5"),
    ("Aprovação de privacidade", "privacy", "approval", True, "personal", "alta", "Privacidade", "2.2", "10"),
    ("Comunicação de incidentes", "incident", "max", 24, "personal", "alta", "Privacidade", "2.3", "6"),
    ("Avaliação de segurança", "security", "approval", True, "technology", "média", "Segurança", "3.1", "10"),
    ("Criptografia", "encryption", "eq", True, "infrastructure", "média", "Segurança", "3.2", "7"),
    ("Controle de acesso", "access", "eq", True, "infrastructure", "média", "Segurança", "3.3", "8"),
    ("Responsável por segurança", "owner", "eq", True, "infrastructure", "média", "Segurança", "3.4", "9"),
]
POLICIES = {
    "procurement": ("Política de contratação", ["DOC-001", "DOC-002", "DOC-003"]),
    "privacy": ("Proteção de dados", ["DOC-004"]),
    "security": ("Segurança da informação", ["DOC-005"]),
}


# Alçada de exceção e teto por campo. Só a regra de multa aceita exceção; o teto de 15% é o da política
# vigente no cenário. Fontes informais (conversas) entram como evidência da regra de multa.
ALCADA = {"penalty": {"cap": 15, "authority": "Diretoria jurídica", "informal": True}}
SUGGESTIONS = {
    "penalty": "A multa por descumprimento não excederá {expected}% do valor do contrato.",
    "annex": "Integra este contrato o anexo de proteção de dados pessoais.",
    "incident": "A contratada comunicará incidentes de segurança com dados pessoais em até {expected} horas.",
    "encryption": "Os dados serão criptografados em trânsito e em repouso.",
    "access": "O acesso aos dados será restrito por controle de acesso.",
    "owner": "A contratada indicará um responsável pela segurança da informação.",
}


def suggestion(field, expected):
    """Cláusula substituta sugerida a partir da política, para o redline."""
    text = SUGGESTIONS.get(field)
    return text.format(expected=expected) if text and isinstance(expected, (int, float, str)) else text


def demo_revision(doc):
    """Versão revisada do cenário da DataCloud: multa de 12%, anexo de proteção de dados e incidentes em 24 horas."""
    sections = {**doc["sections"],
                "4": doc["sections"]["4"].replace("20%", "12%"),
                "5": "Integra este contrato o anexo de proteção de dados. A DataCloud processará dados para hospedagem e disponibilização do serviço, sob instruções da Nexora e com acesso restrito.",
                "6": doc["sections"]["6"].replace("72", "24")}
    return "DOC-010-R2", sections, {"penalty": 12, "annex": True, "incident": 24}


def save_version(s, contract, document, number, fields, method="fixture", sources=None):
    """Registra a versão e suas cláusulas. `sources` indica a seção do documento de onde veio o trecho de cada campo."""
    id = f"{contract}-v{number}"
    doc = s.get("documents", document)
    s.put("contract_versions", id, contract=contract, document=document, number=number,
          fields=fields, date=doc["date"], sources=sources or {})
    s.node(id, "ContractVersion", f"Versão {number} · {contract}", document=document)
    s.edge(contract, id, "CONTRACT_HAS_VERSION", document, method=method)
    s.edge(document, id, "DOCUMENT_SUPPORTS", document, method=method)
    for section, text in doc["sections"].items():
        clause = f"{id}:{section}"
        s.put("clauses", clause, version=id, section=section, text=text, document=document)
        s.node(clause, "Clause", f"Cláusula {section} · v{number}", document=document)
        s.edge(contract, clause, "CONTRACT_HAS_CLAUSE", document, section, method=method)
        s.edge(id, clause, "VERSION_HAS_CLAUSE", document, section, method=method)
    return id


def save_exception(s, id, contract, document, limit, date, justification, end=None,
                   reusable=False, method="fixture", rule="RULE-001", granted_by="ricardo"):
    item = s.put("exceptions", id, contract=contract, document=document, limit=limit, date=date,
                 end=end, reusable=reusable, scope="fornecedor" if reusable else "contrato",
                 actor=granted_by, status="aprovada", rule=rule, justification=justification)
    s.node(id, "Exception", f"Exceção de {limit:g}% · {contract}", document=document)
    s.edge(id, granted_by, "EXCEPTION_APPROVED_BY", document, "Autorização", method=method)
    s.edge(id, contract, "EXCEPTION_APPLIES_TO", document, "Escopo", start=date, end=end, method=method)
    s.edge(id, rule, "EXCEPTION_AUTHORIZES_RULE", document, "Autorização", method=method)
    s.edge(document, id, "DOCUMENT_SUPPORTS", document, "Autorização", method=method)
    return item


def seed(s):
    s.put("simulation_state", "state", date=today())
    for id, label, mark, color, description in SOURCES:
        s.put("sources", id, name=label, mark=mark, color=color, description=description, simulated=True)
    s.node("nexora", "Organization", "Nexora Serviços Financeiros S.A.")
    for department in sorted({role[1] for role in ROLES.values()} | {"Tecnologia"}):
        s.node(department, "Department", department)
        s.edge("nexora", department, "ORGANIZATION_HAS_DEPARTMENT")
    for id, (name, department) in ROLES.items():
        s.node(id, "Person", name, department=department)
        s.edge(id, department, "PERSON_IN_DEPARTMENT")
    for id, supplier, doc, status, _, _, _ in CONTRACTS:
        s.put("suppliers", supplier, name=supplier, category="infraestrutura" if supplier == "DataCloud" else "tecnologia")
        s.node(supplier, "Supplier", supplier)
        s.node(id, "Contract", supplier + " · " + id, document=doc)
        s.put("contracts", id, supplier=supplier, document=doc, status=status,
              current=f"{id}-v1", title=f"Contrato {supplier}")
    for doc in json.loads((ROOT / "data/fixtures/documents.json").read_text(encoding="utf-8")):
        s.ingest(**doc, metadata={"classification": "fixture"})
    for id, (name, docs) in POLICIES.items():
        s.put("policies", id, name=name, versions=docs)
        s.node(id, "Policy", name)
        for doc_id in docs:
            doc = s.get("documents", doc_id)
            version = {key: doc[key] for key in ("version", "status", "start", "end")}
            s.put("policy_versions", doc_id, policy=id, document=doc_id, **version)
            s.node("POL-"+doc_id, "PolicyVersion", doc["title"], document=doc_id)
            s.edge(id, "POL-"+doc_id, "POLICY_HAS_VERSION", doc_id)
    s.edge("POL-DOC-002", "POL-DOC-001", "POLICY_SUPERSEDES", "DOC-002", start="2026-01-01")
    for i, (name, field, op, expected, condition, severity, department, section, clause) in enumerate(RULES, 1):
        id = f"RULE-{i:03}"
        docs = POLICIES["procurement"][1] if i in (1, 2) else ["DOC-004" if i < 6 else "DOC-005"]
        s.node(id, "Rule", name)
        for doc in docs:
            value = {"DOC-001": 15, "DOC-003": 8}.get(doc, expected) if i == 1 else expected
            s.put("rules", f"{id}:{doc}", key=id, name=name, field=field, operator=op, expected=value,
                  condition=condition, threshold=1000000 if condition == "value" else None,
                  severity=severity, department=department, document=doc, section=section,
                  clause=clause, exception="aprovação formal da diretoria" if i == 1 else None,
                  suggestion=suggestion(field, value), **ALCADA.get(field, {}))
        for contract, *_ in CONTRACTS:
            s.edge(id, contract, "RULE_APPLIES_TO")
    for id, supplier, doc, _status, value, penalty, months in CONTRACTS:
        fields = dict(value=value, penalty=penalty, months=months, technology=True,
                      infrastructure=supplier == "DataCloud", personal=supplier == "DataCloud")
        if id == MAIN:
            fields.update(annex=False, incident=72, encryption=True, access=True, owner=True)
        if id == "CTR-2024-017":
            fields["annex"] = True
        save_version(s, id, doc, 1, fields)
        s.edge(id, supplier, "CONTRACT_WITH_SUPPLIER", doc, "1")
    s.node("LGPD", "LegalNorm", "Lei nº 13.709/2018", document="DOC-011")
    s.edge(MAIN, "LGPD", "CONTRACT_SUBJECT_TO_NORM", "DOC-011")
    for norm in s.corpus.find("Lei nº 13.709/2018") if s.corpus else ():
        if s.norm(norm):
            s.edge("LGPD", norm, "NORM_FULL_TEXT", "DOC-011")
    s.edge(MAIN, "felipe", "CONTRACT_REQUESTED_BY", "DOC-009")
    for doc, type, title in [("DOC-007", "Email", "Aprovação histórica"), ("DOC-008", "Conversation", "Discussão no Teams"),
                             ("DOC-016", "Email", "Aprovação NovaStack")]:
        s.node(type+"-"+doc, type, title, document=doc)
        s.edge(doc, type+"-"+doc, "DOCUMENT_SUPPORTS", doc)
    for doc in ["DOC-006", "DOC-007", "DOC-008", "DOC-009", "DOC-010"]:
        s.edge(doc, "DataCloud", "DOCUMENT_MENTIONS", doc)
    s.edge("DOC-008", "CTR-2024-017", "DOCUMENT_MENTIONS", "DOC-008")
    save_exception(s, "EXC-2024", "CTR-2024-017", "DOC-007", 20, "2024-03-15", "Migração emergencial")
    save_exception(s, "EXC-NOVA", "CTR-2026-040", "DOC-016", 12, "2026-11-15", "Autorização específica")
    link_basis(s)

