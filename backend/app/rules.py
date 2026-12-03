from uuid import uuid4

from .store import DATE, ROLES

OK, FAIL, PENDING, NA, EXCEPTION, UNKNOWN = (
    "CONFORME", "NÃO CONFORME", "PENDENTE", "NÃO APLICÁVEL", "EXCEÇÃO APROVADA", "INFORMAÇÃO INSUFICIENTE"
)


def active(s):
    return [p for p in s.all("policy_versions") if p["status"] == "vigente"
            and p["start"] <= DATE and (not p["end"] or p["end"] >= DATE)]


def live_rules(s):
    docs = {p["document"] for p in active(s)}
    return [r for r in s.all("rules") if r["document"] in docs]


def scope(s, exception, contract):
    if exception["contract"] == contract["id"]:
        return True
    origin = s.get("contracts", exception["contract"])
    return exception["reusable"] and origin["supplier"] == contract["supplier"]


def valid(s, exception, contract):
    return (exception["status"] == "aprovada" and exception["rule"] == "RULE-001"
            and ROLES.get(exception["actor"], ("", ""))[1] == "Diretoria jurídica"
            and exception["date"] <= DATE and (not exception["end"] or exception["end"] >= DATE)
            and scope(s, exception, contract))


def evidence(s, doc, section, entity, rule, run):
    document = s.get("documents", doc)
    if section not in document["sections"]:
        return None
    return {"id": f"{run}:{doc}:{section}:{rule}", "document": doc, "section": section,
            "excerpt": document["sections"][section], "entity": entity, "rule": rule, "date": DATE}


def evaluate(s, contract, run="context"):
    version = s.get("contract_versions", contract["current"])
    fields = version["fields"]
    approvals = {a["field"] for a in s.all("approvals") if a["version"] == version["id"]}
    related = [e for e in s.all("exceptions")
               if s.get("contracts", e["contract"])["supplier"] == contract["supplier"]]
    results = []
    for rule in live_rules(s):
        key, field, condition = rule["key"], rule["field"], rule["condition"]
        applies = fields.get(condition) if condition else True
        if condition == "value" and applies is not None:
            applies = applies > rule["threshold"]
        actual = fields.get(field)
        authorized = next((e for e in related if actual is not None and field == "penalty"
                           and valid(s, e, contract) and actual <= e["limit"]), None)
        expected = rule["expected"]
        if applies is None:
            status, explanation = UNKNOWN, "A condição de aplicabilidade requer confirmação."
        elif not applies:
            status, explanation = NA, "A condição de aplicabilidade não está presente nesta versão."
        elif rule["operator"] == "approval":
            status = OK if field in approvals else PENDING
            explanation = f"{rule['department']}: " + ("aprovação registrada para esta versão." if status == OK else
                                                         "aprovação formal pendente para esta versão.")
        elif actual is None:
            status, explanation = UNKNOWN, "O dado necessário não está estruturado na versão analisada."
        elif (actual <= expected if rule["operator"] == "max" else actual == expected):
            status, explanation = OK, "A versão atende ao requisito da política."
        elif authorized:
            status, explanation = EXCEPTION, f"Multa de {actual}% coberta pela autorização de até {authorized['limit']}%."
        elif field == "penalty":
            status, explanation = FAIL, f"Multa de {actual}% excede o limite vigente de {expected}% sem autorização aplicável para esse valor."
        elif field == "incident":
            status, explanation = FAIL, f"O prazo de {actual} horas excede o limite interno de {expected} horas."
        else:
            status, explanation = FAIL, "A versão não contém o requisito previsto na política."
        references = [(version["document"], rule["clause"]), (rule["document"], rule["section"])]
        references += [(a["document"], "Aprovação") for a in s.all("approvals")
                       if a["version"] == version["id"] and a["field"] == field]
        if field == "penalty":
            references.extend((e["document"], section) for e in related for section in ("Autorização", "Escopo"))
            historical = {p["document"] for p in s.all("policy_versions") if p["status"] == "substituída"}
            references.extend((r["document"], r["section"]) for r in s.all("rules")
                              if r["key"] == key and r["document"] in historical)
            for link in s.all("relationships"):
                if link["type"] == "DOCUMENT_MENTIONS" and link["target"] == contract["supplier"]:
                    note = s.get("documents", link["source"])
                    if note and note["status"] == "informal" and note.get("metadata", {}).get("classification") == "fixture":
                        references.extend((note["id"], section) for section in note["sections"])
        evidences = [e for doc, section in references
                     if (e := evidence(s, doc, section, contract["id"], key, run))]
        results.append(dict(id=f"{run}:{key}", contract=contract["id"], version=version["id"],
                            run=run, rule=key, name=rule["name"], field=field,
                            clause=f"{version['id']}:{rule['clause']}", status=status,
                            actual=actual, expected=expected, severity=rule["severity"],
                            responsible=rule["department"], explanation=explanation, evidences=evidences,
                            recommendation={FAIL: "Adequar a cláusula ou obter autorização quando prevista.",
                                            PENDING: "Encaminhar ao departamento responsável.",
                                            UNKNOWN: "Confirmar o dado com o responsável."}.get(status, "")))
    return results


def review(s, contract, actor):
    run = "REV-" + uuid4().hex[:12]
    entries = evaluate(s, contract, run)
    ready = all(f["status"] in (OK, NA, EXCEPTION) for f in entries)
    record = s.put("reviews", run, contract=contract["id"], version=contract["current"],
                   actor=actor, date=DATE, ready=ready, policy=[p["document"] for p in active(s)])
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
            s.node(obligation, "Obligation", item["name"])
            s.edge(contract["id"], obligation, "CONTRACT_REQUIRES_OBLIGATION", method="regra")
            s.edge(obligation, item["responsible"], "APPROVAL_REQUIRED_FROM", method="regra")
        if item["status"] == FAIL:
            risk = item["id"] + ":risk"
            s.node(risk, "Risk", item["name"])
            s.edge(run, risk, "REVIEW_IDENTIFIES_RISK", method="regra")
            for ev in item["evidences"]:
                s.edge(risk, ev["id"], "RISK_SUPPORTED_BY_EVIDENCE", ev["document"], ev["section"], method="regra")
            s.audit("Risco identificado", contract["id"], actor, item["name"])
        if item["status"] in (OK, FAIL) and s.get("entities", item["clause"]):
            kind = "CLAUSE_VIOLATES_RULE" if item["status"] == FAIL else "CLAUSE_SATISFIES_RULE"
            ev = item["evidences"][0]
            s.edge(item["clause"], item["rule"], kind, ev["document"], ev["section"], method="regra")
    s.put("contracts", **{**contract, "review": run, "ready": ready})
    if ready and not contract.get("ready") and contract["status"] == "em revisão":
        id = "DEC-" + run
        s.put("decisions", id, contract=contract["id"], version=contract["current"], actor=actor,
              date=DATE, title="Apto para encaminhamento à formalização", document=None, review=run)
        s.node(id, "Decision", "Encaminhamento à formalização")
        s.edge(id, run, "DECISION_BASED_ON", method="regra")
        s.audit("Encaminhamento registrado", contract["id"], actor, id)
    return {**record, "findings": entries}


def impact(s, target="DOC-003"):
    rules = {r["document"]: r for r in s.all("rules") if r["key"] == "RULE-001"}
    old, new = rules["DOC-002"], rules[target]
    rows = []
    for contract in s.all("contracts"):
        if contract["status"] == "encerrado":
            continue
        version = s.get("contract_versions", contract["current"])
        penalty = version["fields"].get("penalty")
        exception = next((e for e in s.all("exceptions") if penalty is not None
                          and valid(s, e, contract) and penalty <= e["limit"]), None)
        if penalty is None:
            status = "Informação insuficiente"
        elif penalty <= new["expected"] or new["expected"] >= old["expected"]:
            status = "Não afetado"
        elif exception:
            status = "Exceção específica, requer avaliação"
        elif penalty > old["expected"]:
            status = "Não conformidade preexistente"
        elif contract["status"] == "assinado":
            status = "Contrato assinado, possível impacto"
        else:
            status = "Revisão em andamento, nova adequação necessária"
        rows.append(dict(contract=contract["id"], supplier=contract["supplier"], penalty=penalty,
                         status=status, exception=exception, affected=penalty is not None and
                         new["expected"] < old["expected"] and penalty > new["expected"] and
                         (exception is not None or penalty <= old["expected"]),
                         documents=[version["document"], old["document"], target],
                         path=[contract["id"], "RULE-001", "POL-"+target]))
    return dict(old=old["expected"], new=new["expected"], rows=rows,
                affected=sum(row["affected"] for row in rows))

