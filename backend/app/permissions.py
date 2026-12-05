"""Permissões por perfil (RBAC). Cada operação exige uma permissão, verificada com o ator da sessão.

A matriz padrão fica aqui. `data/permissions.json` (opcional) substitui o conjunto de cada perfil, por exemplo
para ligar um provedor de identidade a outra política de alçadas. Alçadas de exceção, como teto e departamento
autorizador, ficam na própria regra (`cap` e `authority`) e são conferidas pelo motor.
"""
import json
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException

from .config import ROOT

DEFAULT = {
    "mariana": {"contract:review", "contract:revise", "document:write", "document:delete", "process:write",
                "process:delete", "impact:run"},
    "ricardo": {"contract:review", "exception:grant", "policy:publish", "policy:draft", "impact:run",
                "document:write", "document:delete", "process:write", "process:delete", "process:all", "demo:reset",
                "notification:configure"},
    "beatriz": {"contract:review", "approval:privacy", "impact:run"},
    "camila": {"contract:review", "approval:security", "impact:run"},
    "andre": {"contract:review", "approval:finance", "impact:run"},
    "felipe": {"contract:review", "impact:run"},
}


@lru_cache(maxsize=4)
def _override(path, mtime):
    return {role: set(items) for role, items in json.loads(Path(path).read_text(encoding="utf-8")).items()}


def permissions(actor):
    table = {role: set(items) for role, items in DEFAULT.items()}
    path = ROOT / "data" / "permissions.json"
    if path.is_file():
        table.update(_override(str(path), path.stat().st_mtime_ns))
    return table.get(actor, set())


def require(actor, permission):
    if permission not in permissions(actor):
        raise HTTPException(403, "Perfil simulado sem autoridade para esta ação.")
