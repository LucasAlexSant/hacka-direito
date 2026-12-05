"""Sessão por token assinado (HMAC-SHA256). O ator de cada operação vem do token, nunca do corpo ou da query.

`POST /api/auth/login` emite o token para um perfil simulado. Ele só funciona com `LEXGRAPH_DEMO_LOGIN=1`
(padrão da demonstração). Em produção, a emissão deve vir de um provedor de identidade (OIDC/SSO), que
substitui `issue` mantendo `current_actor`. Defina `LEXGRAPH_AUTH_SECRET` em qualquer ambiente compartilhado;
sem ele, os tokens valem só até o processo reiniciar.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from .config import setting
from .store import ROLES

TTL_SECONDS = 8 * 3600
_EPHEMERAL = secrets.token_bytes(32)


def secret():
    value = setting("LEXGRAPH_AUTH_SECRET")
    return value.encode() if value else _EPHEMERAL


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body):
    return _b64(hmac.new(secret(), body.encode(), hashlib.sha256).digest())


def demo_login_enabled():
    return setting("LEXGRAPH_DEMO_LOGIN", "1") == "1"


def issue(actor, now=None):
    now = int(time.time()) if now is None else now
    body = _b64(json.dumps({"sub": actor, "exp": now + TTL_SECONDS}, separators=(",", ":")).encode())
    return f"{body}.{_sign(body)}"


def verify(token, now=None):
    """Perfil do token válido e não expirado; None caso contrário."""
    try:
        body, signature = token.split(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(signature, _sign(body)):
        return None
    try:
        claims = json.loads(_unb64(body))
    except (ValueError, UnicodeDecodeError):
        return None
    now = int(time.time()) if now is None else now
    if claims.get("exp", 0) < now or claims.get("sub") not in ROLES:
        return None
    return claims["sub"]


def current_actor(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    actor = verify(token.strip()) if scheme.lower() == "bearer" and token.strip() else None
    if not actor:
        raise HTTPException(401, "Sessão ausente ou expirada. Entre novamente.",
                            headers={"WWW-Authenticate": "Bearer"})
    return actor


Actor = Annotated[str, Depends(current_actor)]
