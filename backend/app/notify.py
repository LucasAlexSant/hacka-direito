"""Notificações do fluxo de aprovação por webhook (Teams, Slack ou outro sistema que aceite JSON com `text`).

Ativado por `LEXGRAPH_WEBHOOK_URL` e pelo provedor `webhook` em `LEXGRAPH_APPROVED_PROVIDERS`. As mensagens trazem
identificadores de contrato, versão e pendência, sem dados pessoais das partes. A operação grava a notificação
na mesma transação; o envio sai depois do commit, para não segurar a escrita durante a chamada de rede.
"""
from uuid import uuid4

import httpx

from . import governance
from .config import setting
from .store import today

TIMEOUT = 5


def enabled():
    return bool(setting("LEXGRAPH_WEBHOOK_URL")) and governance.approved("webhook")


def enqueue(s, text):
    if enabled():
        s.put("notifications", "NTF-" + uuid4().hex[:12], text=text, status="pendente", date=today())


def dispatch(session):
    """Envia as notificações pendentes. Devolve quantas saíram. Falhas ficam registradas como `falha`."""
    url = setting("LEXGRAPH_WEBHOOK_URL")
    if not enabled():
        return 0
    with session() as s:
        pending = [n for n in s.all("notifications") if n["status"] == "pendente"]
    sent = 0
    for note in pending:
        try:
            httpx.post(url, json={"text": note["text"]}, timeout=TIMEOUT).raise_for_status()
            status = "enviada"
            sent += 1
        except httpx.HTTPError:
            status = "falha"
        with session(True) as s:
            s.put("notifications", note["id"], **{**{k: v for k, v in note.items() if k != "id"}, "status": status})
            s.put("transmissions", "TX-" + uuid4().hex[:12], provider="webhook", purpose="notificação",
                  actor="sistema", date=today(), documents=[], masked=0, bytes=len(note["text"].encode()),
                  sha256=governance.digest([note["text"]]), status=status, prompt_version=None)
    return sent
