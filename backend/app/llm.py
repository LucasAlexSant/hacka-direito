"""Provedores de IA: interface comum, ordem de fallback, telemetria e versão dos prompts.

Uma chamada só sai para um provedor que esteja aprovado (`governance.approved`) e configurado. Sem nenhum, a
chamada não ocorre e `complete` devolve o motivo. Cada tentativa vira um registro de envio na governança.
"""
import json
import time

import httpx

from . import governance
from .config import setting

# Versão dos prompts de geração e extração. Vai na telemetria de cada chamada.
PROMPT_VERSION = "2026-12-1"
ERRORS = (httpx.HTTPError, ValueError, AttributeError, KeyError, TypeError, IndexError)


class NeuraLake:
    name = "neuralake"
    endpoint = "https://api.neuralake.cloud/v1/chat/completions"

    def configured(self):
        return bool(setting("NEURALAKE_API_KEY"))

    def request(self, messages, max_tokens, timeout):
        return httpx.post(self.endpoint, headers={"Authorization": "Bearer " + setting("NEURALAKE_API_KEY")},
                          json={"model": "text", "messages": messages, "max_tokens": max_tokens}, timeout=timeout)


class LocalModel:
    """Servidor com API compatível com OpenAI (por exemplo, Ollama ou vLLM) em `LEXGRAPH_LOCAL_LLM_URL`.
    Útil para manter os dados dentro da infraestrutura ou com residência no Brasil."""
    name = "local"

    def configured(self):
        return bool(setting("LEXGRAPH_LOCAL_LLM_URL"))

    def request(self, messages, max_tokens, timeout):
        headers = {}
        if setting("LEXGRAPH_LOCAL_LLM_KEY"):
            headers["Authorization"] = "Bearer " + setting("LEXGRAPH_LOCAL_LLM_KEY")
        return httpx.post(setting("LEXGRAPH_LOCAL_LLM_URL"), headers=headers, timeout=timeout,
                          json={"model": setting("LEXGRAPH_LOCAL_LLM_MODEL", "local"), "messages": messages,
                                "max_tokens": max_tokens})


PROVIDERS = {p.name: p for p in (NeuraLake(), LocalModel())}


def order():
    names = [n.strip() for n in setting("LEXGRAPH_LLM_ORDER", "neuralake").split(",")]
    return [PROVIDERS[n] for n in names if n in PROVIDERS]


def usable(only=None):
    """Provedores aprovados e configurados. Com `only`, considera só os nomes dados, mesmo fora de
    LEXGRAPH_LLM_ORDER (sala em segredo usa só `local`)."""
    pool = order() if only is None else [p for p in PROVIDERS.values() if p.name in only]
    return [p for p in pool if governance.approved(p.name) and p.configured()]


def available(only=None):
    return bool(usable(only))


def complete(messages, *, max_tokens=900, timeout=45, purpose="consulta", documents=(), masked=0, only=None):
    """Resposta do primeiro provedor aprovado e configurado que responder.

    Devolve `text` (None se todos falharem) e `telemetry`: tentativas, latência, tokens, hash do que foi enviado
    e versão do prompt. Os `messages` já devem estar mascarados quando há dados pessoais.
    """
    sent = governance.digest(messages)
    attempts, text, model, tokens = [], None, None, {}
    for provider in usable(only):
        started = time.monotonic()
        try:
            response = provider.request(messages, max_tokens, timeout)
            response.raise_for_status()
            body = response.json()
            text = body["choices"][0]["message"]["content"].strip()
            model = body.get("model", "text")
            usage = body.get("usage") or {}
            tokens = {"prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens")}
            attempts.append({"provider": provider.name, "status": "ok",
                             "latency_ms": round((time.monotonic() - started) * 1000)})
            break
        except ERRORS as error:
            attempts.append({"provider": provider.name, "status": type(error).__name__,
                             "latency_ms": round((time.monotonic() - started) * 1000)})
    telemetry = {"purpose": purpose, "prompt_version": PROMPT_VERSION, "sha256": sent,
                 "bytes": len(json.dumps(messages, ensure_ascii=False).encode()), "documents": list(documents),
                 "masked": masked,
                 "attempts": attempts, "provider": next((a["provider"] for a in attempts if a["status"] == "ok"), None),
                 "model": model, "status": "ok" if text is not None else "indisponível",
                 "latency_ms": sum(a["latency_ms"] for a in attempts), **tokens}
    if text is None and not attempts:
        telemetry["status"] = "sem provedor aprovado e configurado"
    return {"text": text, "provider": telemetry["provider"], "model": model, "telemetry": telemetry}
