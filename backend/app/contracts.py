"""Versões contratuais: registro de uma versão com campos confirmados e revisão automática."""
from fastapi import HTTPException

from .rules import review
from .seed import save_version


def require_review(contract):
    if contract["status"] != "em revisão":
        raise HTTPException(409, "Esta ação exige um contrato em revisão.")


def apply_version(s, contract, document_id, fields, actor, method="extração", sources=None):
    """Nova versão do contrato com os campos confirmados. A revisão roda em seguida, com a versão nova.
    `sources` (campo → seção do documento) faz a evidência citar a cláusula de onde veio cada valor."""
    current = s.get("contract_versions", contract["current"])
    number = current["number"] + 1
    new = save_version(s, contract["id"], document_id, number, {**current["fields"], **fields}, method=method,
                       sources=sources)
    s.audit("Contrato atualizado", contract["id"], actor, f"{current['id']} → {new}")
    return review(s, {**contract, "current": new, "document": document_id, "ready": False}, actor)
