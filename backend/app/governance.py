"""Governança de provedores externos.

- Aprovação: um provedor só recebe dados se estiver em `LEXGRAPH_APPROVED_PROVIDERS`. A mesma regra vale para
  a NeuraLake, o Jev e o modelo local.
- Mascaramento: CPF, e-mail, telefone e nomes de pessoas físicas das partes saem como rótulos antes do envio.
- Registro: cada tentativa de envio fica em `transmissions` (provedor, fontes, bytes, hash, dados mascarados)
  e cada chamada de IA em `llm_calls` (latência, tokens, versão do prompt, status).
"""
import hashlib
import json
import re
from uuid import uuid4

from fastapi import HTTPException

from .config import setting
from .store import today

PROVIDER_LABELS = {"neuralake": "NeuraLake", "local": "Modelo local", "typesafe": "TypeSafe (Jev)",
                   "brasilapi": "BrasilAPI (situação do CNPJ)"}
CPF = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b|\b\d{11}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\(\d{2}\)\s?9?\d{4}-\d{4}\b|\b\d{2}\s9\d{4}-\d{4}\b")
COMPANY = re.compile(r"\b(?:ltda|s\.?\s?a\.?|s/a|eireli|epp|me|companhia|cia|banco|bank|sociedade)\b", re.I)


def approved(provider):
    return provider in {p.strip() for p in setting("LEXGRAPH_APPROVED_PROVIDERS").split(",") if p.strip()}


def require(provider):
    if not approved(provider):
        raise HTTPException(503, f"O provedor {PROVIDER_LABELS.get(provider, provider)} não está aprovado para "
                                 "receber dados. Aprove-o em LEXGRAPH_APPROVED_PROVIDERS após a análise da política de dados.")


def mask(text, names=()):
    """Texto com dados pessoais substituídos por rótulos, e a quantidade de substituições."""
    count = 0

    def sub(pattern, label, value):
        nonlocal count
        value, n = pattern.subn(label, value)
        count += n
        return value

    text = sub(CPF, "[CPF]", text)
    text = sub(EMAIL, "[E-MAIL]", text)
    text = sub(PHONE, "[TELEFONE]", text)
    for name in sorted({n.strip() for n in names if n and len(n.strip()) >= 3}, key=len, reverse=True):
        text, n = re.subn(re.escape(name), "[PARTE]", text, flags=re.I)
        count += n
    return text, count


def mask_payload(value, names=()):
    """Aplica `mask` a cada texto de uma estrutura JSON. Devolve a estrutura e o total de substituições."""
    total = 0

    def walk(item):
        nonlocal total
        if isinstance(item, str):
            masked, n = mask(item, names)
            total += n
            return masked
        if isinstance(item, list):
            return [walk(i) for i in item]
        if isinstance(item, dict):
            return {k: walk(v) for k, v in item.items()}
        return item

    return walk(value), total


def personal_names(parties):
    """Nomes de pessoas físicas entre as partes de um processo: sem CNPJ e sem marca de empresa."""
    return [p["name"] for p in parties or [] if not p.get("cnpj") and not COMPANY.search(p.get("name", ""))]


def digest(messages):
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def record(s, actor, telemetry):
    """Grava as chamadas e os envios de uma operação de IA. `telemetry` vem de `llm.complete` ou de `jev`."""
    if not telemetry:
        return
    documents = telemetry.get("documents", [])
    for attempt in telemetry.get("attempts", []):
        s.put("transmissions", "TX-" + uuid4().hex[:12], provider=attempt["provider"], purpose=telemetry["purpose"],
              actor=actor, date=today(), documents=documents, masked=telemetry.get("masked", 0),
              sha256=telemetry["sha256"], bytes=telemetry["bytes"], status=attempt["status"],
              prompt_version=telemetry.get("prompt_version"))
        s.audit("Envio a provedor externo", attempt["provider"], actor,
                f"{telemetry['purpose']} · {len(documents)} fonte(s) · {telemetry.get('masked', 0)} dado(s) mascarado(s)"
                f" · {attempt['status']}")
    s.put("llm_calls", "CALL-" + uuid4().hex[:12], actor=actor, date=today(),
          **{k: v for k, v in telemetry.items() if k not in ("attempts", "documents")},
          documents=len(documents))
