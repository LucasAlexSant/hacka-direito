import re
from datetime import date
from uuid import uuid4

from . import prazos
from .store import ROLES, today

OK, FAIL, PENDING, NA, EXCEPTION, UNKNOWN = (
    "CONFORME", "NÃO CONFORME", "PENDENTE", "NÃO APLICÁVEL", "EXCEÇÃO APROVADA", "INFORMAÇÃO INSUFICIENTE"
)
# Operadores de regra. `expected` é número para max/min/eq, [inferior, superior] para between, lista para in,
# padrão para regex, data ISO para date_max, e True/False para approval e exists.
OPERATORS = ("max", "min", "eq", "between", "in", "exists", "regex", "date_max", "approval")
DEFAULT_SLA_DAYS = 5


def compare(operator, actual, expected):
    if operator == "max":
        return actual <= expected
    if operator == "min":
        return actual >= expected
    if operator == "eq":
        return actual == expected
    if operator == "between":
        low, high = expected
        return low <= actual <= high
    if operator == "in":
        return actual in expected
    if operator == "exists":
        return actual not in (None, "", [])
    if operator == "regex":
        return re.search(expected, str(actual)) is not None
    if operator == "date_max":
        return date.fromisoformat(str(actual)[:10]) <= date.fromisoformat(expected)
    raise ValueError(f"Operador desconhecido: {operator}")


def describe(operator, expected):
    return {"max": f"no máximo {expected}", "min": f"no mínimo {expected}", "eq": f"igual a {expected}",
            "between": f"entre {expected[0]} e {expected[1]}" if isinstance(expected, list) and len(expected) == 2 else str(expected),
            "in": "um dos valores " + ", ".join(map(str, expected)) if isinstance(expected, list) else str(expected),
            "exists": "presente", "regex": f"conforme o padrão {expected}", "date_max": f"até {expected}",
            "approval": "aprovação registrada"}.get(operator, str(expected))


def active(s):
    return [p for p in s.all("policy_versions") if p["status"] == "vigente"
            and p["start"] <= today() and (not p["end"] or p["end"] >= today())]


def live_rules(s):
    docs = {p["document"] for p in active(s)}
    return [r for r in s.all("rules") if r["document"] in docs]


def rule_of(s, key):
    """Regra de uma chave na versão vigente (ou, se nenhuma estiver vigente, na primeira versão registrada)."""
    rules = [r for r in s.all("rules") if r["key"] == key]
    live = {p["document"] for p in active(s)}
    return next((r for r in rules if r["document"] in live), rules[0] if rules else None)


def scope(s, exception, contract):
    if exception["contract"] == contract["id"]:
        return True
    origin = s.get("contracts", exception["contract"])
    return exception["reusable"] and origin["supplier"] == contract["supplier"]


def valid(s, exception, contract):
    """Exceção aprovada, dentro da validade e do escopo, concedida por quem tem a alçada da regra e dentro do teto."""
    rule = rule_of(s, exception["rule"])
    if rule is None or exception["status"] != "aprovada":
        return False
    authority = rule.get("authority")
    if authority and ROLES.get(exception["actor"], ("", ""))[1] != authority:
        return False
    if rule.get("cap") is not None and exception["limit"] > rule["cap"]:
        return False
    return (exception["date"] <= today() and (not exception["end"] or exception["end"] >= today())
            and scope(s, exception, contract))


def evidence(s, doc, section, entity, rule, run):
    document = s.get("documents", doc)
    if section not in document["sections"]:
        return None
    return {"id": f"{run}:{doc}:{section}:{rule}", "document": doc, "section": section,
            "excerpt": document["sections"][section], "entity": entity, "rule": rule, "date": today()}


def sla_due(days=DEFAULT_SLA_DAYS):
    return prazos.add_business(date.fromisoformat(today()), days).isoformat()


def evaluate(s, contract, run="context"):
    version = s.get("contract_versions", contract["current"])
    fields = version["fields"]
    approvals = {a["field"] for a in s.all("approvals") if a["version"] == version["id"]}
    related = [e for e in s.all("exceptions")
               if s.get("contracts", e["contract"])["supplier"] == contract["supplier"]]
    results = []
    for rule in live_rules(s):
        key, field, condition, operator = rule["key"], rule["field"], rule["condition"], rule["operator"]
        applies = fields.get(condition) if condition else True
        if condition == "value" and applies is not None:
            applies = applies > rule["threshold"]
        actual = fields.get(field)
        expected = rule["expected"]
        authorized = None
        if operator == "max" and actual is not None:
            authorized = next((e for e in related if e["rule"] == key and valid(s, e, contract)
                               and actual <= e["limit"]), None)
        if applies is None:
            status, explanation = UNKNOWN, "A condição de aplicabilidade requer confirmação."
        elif not applies:
            status, explanation = NA, "A condição de aplicabilidade não está presente nesta versão."
        elif operator == "approval":
            status = OK if field in approvals else PENDING
            explanation = f"{rule['department']}: " + ("aprovação registrada para esta versão." if status == OK else
                                                         "aprovação formal pendente para esta versão.")
        elif actual is None and operator != "exists":
            status, explanation = UNKNOWN, "O dado necessário não está estruturado na versão analisada."
        elif compare(operator, actual, expected):
            status, explanation = OK, "A versão atende ao requisito da política."
        elif authorized:
            status, explanation = EXCEPTION, f"Valor de {actual} coberto pela autorização de até {authorized['limit']}."
        elif field == "penalty":
            status, explanation = FAIL, f"Multa de {actual}% excede o limite vigente de {expected}% sem autorização aplicável para esse valor."
        elif field == "incident":
            status, explanation = FAIL, f"O prazo de {actual} horas excede o limite interno de {expected} horas."
        else:
            status, explanation = FAIL, (f"{rule['name']}: o valor {actual!r} não atende ao requisito "
                                         f"({describe(operator, expected)}).")
        references = [(version["document"], rule["clause"]), (rule["document"], rule["section"])]
        if version.get("sources", {}).get(field):
            references.append((version["document"], version["sources"][field]))
        references += [(a["document"], "Aprovação") for a in s.all("approvals")
                       if a["version"] == version["id"] and a["field"] == field]
        references.extend((e["document"], section) for e in related if e["rule"] == key
                          for section in ("Autorização", "Escopo"))
        historical = {p["document"] for p in s.all("policy_versions") if p["status"] == "substituída"}
        references.extend((r["document"], r["section"]) for r in s.all("rules")
                          if r["key"] == key and r["document"] in historical)
        if rule.get("informal"):
            # Notas informais do fornecedor (por exemplo, conversas) entram como fonte, marcadas como opinião.
            for link in s.all("relationships"):
                if link["type"] == "DOCUMENT_MENTIONS" and link["target"] == contract["supplier"]:
                    note = s.get("documents", link["source"])
                    if note and note["status"] == "informal" and note.get("metadata", {}).get("classification") == "fixture":
                        references.extend((note["id"], section) for section in note["sections"])
        evidences = [e for doc, section in references
                     if (e := evidence(s, doc, section, contract["id"], key, run))]
        results.append(dict(id=f"{run}:{key}", contract=contract["id"], version=version["id"],
                            run=run, rule=key, name=rule["name"], field=field, operator=operator,
                            clause=f"{version['id']}:{rule['clause']}", status=status,
                            actual=actual, expected=expected, severity=rule["severity"],
                            responsible=rule["department"], explanation=explanation, evidences=evidences,
                            suggestion=rule.get("suggestion"),
                            recommendation={FAIL: "Adequar a cláusula ou obter autorização quando prevista.",
                                            PENDING: "Encaminhar ao departamento responsável.",
                                            UNKNOWN: "Confirmar o dado com o responsável."}.get(status, "")))
    return results


def review(s, contract, actor):
    run = "REV-" + uuid4().hex[:12]
    entries = evaluate(s, contract, run)
    ready = all(f["status"] in (OK, NA, EXCEPTION) for f in entries)
    record = s.put("reviews", run, contract=contract["id"], version=contract["current"],
                   actor=actor, date=today(), ready=ready, policy=[p["document"] for p in active(s)])
    s.node(run, "Review", "Revisão · " + contract["id"])
    s.edge(contract["id"], run, "CONTRACT_HAS_REVIEW", contract["document"], method="regra")
    s.audit("Revisão executada", contract["id"], actor, run)
    for p in active(s):
        s.edge(contract["id"], "POL-"+p["document"], "CONTRACT_GOVERNED_BY", p["document"], method="regra")
    for item in entries:
        s.put("findings", **item)
        for ev in item["evidences"]:
            s.put("evidences", **ev)
            s.node(ev["id"], "Evidence", f"{ev['document']} · {ev['section']}", document=ev["document"])
        if item["status"] == PENDING:
            obligation = f"{contract['id']}:{item['rule']}"
            s.node(obligation, "Obligation", item["name"], due=sla_due())
            s.edge(contract["id"], obligation, "CONTRACT_REQUIRES_OBLIGATION", method="regra")
            s.edge(obligation, item["responsible"], "APPROVAL_REQUIRED_FROM", method="regra")
        if item["status"] == FAIL:
            risk = item["id"] + ":risk"
            s.node(risk, "Risk", item["name"])
            s.edge(run, risk, "REVIEW_IDENTIFIES_RISK", method="regra")
            for ev in item["evidences"]:
                s.edge(risk, ev["id"], "RISK_SUPPORTED_BY_EVIDENCE", ev["document"], ev["section"], method="regra")
            s.audit("Risco identificado", contract["id"], actor, item["name"])
        if item["status"] in (OK, FAIL) and s.get("entities", item["clause"]) and item["evidences"]:
            kind = "CLAUSE_VIOLATES_RULE" if item["status"] == FAIL else "CLAUSE_SATISFIES_RULE"
            ev = item["evidences"][0]
            s.edge(item["clause"], item["rule"], kind, ev["document"], ev["section"], method="regra")
    s.put("contracts", **{**contract, "review": run, "ready": ready})
    if ready and not contract.get("ready") and contract["status"] == "em revisão":
        id = "DEC-" + run
        s.put("decisions", id, contract=contract["id"], version=contract["current"], actor=actor,
              date=today(), title="Apto para encaminhamento à formalização", document=None, review=run)
        s.node(id, "Decision", "Encaminhamento à formalização")
        s.edge(id, run, "DECISION_BASED_ON", method="regra")
        s.audit("Encaminhamento registrado", contract["id"], actor, id)
    return {**record, "findings": entries}


def impact(s, target):
    """Efeito de publicar a política `target` sobre a carteira: compara, regra a regra, com a versão vigente
    da mesma política. Só regras de teto (`max`) que ficaram mais rígidas geram linhas."""
    new_doc = s.get("policy_versions", target)
    if new_doc is None:
        raise ValueError("Versão de política desconhecida.")
    current = [p for p in s.all("policy_versions") if p["policy"] == new_doc["policy"]
               and p["status"] == "vigente" and p["document"] != target]
    if not current:
        raise ValueError("Não há versão vigente da mesma política para comparar.")
    old_doc = current[0]["document"]
    old_rules = {r["key"]: r for r in s.all("rules") if r["document"] == old_doc}
    new_rules = {r["key"]: r for r in s.all("rules") if r["document"] == target}
    changes = [(key, old_rules[key], new) for key, new in new_rules.items()
               if key in old_rules and new["operator"] == "max" and new["expected"] < old_rules[key]["expected"]]
    rows = []
    for contract in s.all("contracts"):
        if contract["status"] == "encerrado":
            continue
        version = s.get("contract_versions", contract["current"])
        for key, old, new in changes:
            field = new["field"]
            actual = version["fields"].get(field)
            exception = next((e for e in s.all("exceptions") if e["rule"] == key and actual is not None
                              and valid(s, e, contract) and actual <= e["limit"]), None)
            if actual is None:
                status = "Informação insuficiente"
            elif actual <= new["expected"] or new["expected"] >= old["expected"]:
                status = "Não afetado"
            elif exception:
                status = "Exceção específica, requer avaliação"
            elif actual > old["expected"]:
                status = "Não conformidade preexistente"
            elif contract["status"] == "assinado":
                status = "Contrato assinado, possível impacto"
            else:
                status = "Revisão em andamento, nova adequação necessária"
            rows.append(dict(contract=contract["id"], supplier=contract["supplier"], rule=key, name=new["name"],
                             field=field, penalty=actual if field == "penalty" else None, actual=actual,
                             old=old["expected"], new=new["expected"], status=status, exception=exception,
                             affected=actual is not None and actual > new["expected"] and
                             (exception is not None or actual <= old["expected"]),
                             documents=[version["document"], old["document"], target],
                             path=[contract["id"], key, "POL-" + target]))
    first = changes[0] if changes else (None, {"expected": None}, {"expected": None})
    return dict(old=first[1]["expected"], new=first[2]["expected"], rows=rows,
                affected=sum(row["affected"] for row in rows),
                changes=[{"rule": key, "name": new["name"], "old": old["expected"], "new": new["expected"]}
                         for key, old, new in changes])
