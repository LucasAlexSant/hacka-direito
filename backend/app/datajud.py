"""Monitor de processos pela API pública do DataJud (CNJ).

Consulta o número CNJ no tribunal de origem e compara os movimentos com os já registrados no processo. Exige a
chave pública do DataJud em `DATAJUD_API_KEY` (cadastro no portal do CNJ) e o provedor `datajud` em
`LEXGRAPH_APPROVED_PROVIDERS`. A requisição leva apenas o número do processo, que é público.
"""
import re
from datetime import date

import httpx

from . import governance
from .config import setting

ENDPOINT = "https://api-publica.datajud.cnj.jus.br/api_publica_{alias}/_search"


class DataJudError(Exception):
    pass


def api_key():
    return setting("DATAJUD_API_KEY")


def alias(court):
    """Alias do índice no DataJud: a sigla do tribunal em minúsculas (tjsp, trf3, tre-sp, stj)."""
    if not court or court == "Não identificado":
        return None
    return court.lower()


def fetch(number, court, key):
    """Resposta bruta da API para o número CNJ. Levanta DataJudError com motivo legível."""
    index = alias(court)
    if index is None:
        raise DataJudError("Tribunal de origem não identificado pelo número CNJ.")
    digits = "".join(c for c in number if c.isdigit())
    try:
        response = httpx.post(ENDPOINT.format(alias=index),
                              headers={"Authorization": "APIKey " + key, "Content-Type": "application/json"},
                              json={"query": {"match": {"numeroProcesso": digits}}}, timeout=30)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        raise DataJudError(f"DataJud respondeu HTTP {error.response.status_code}.") from error
    except (httpx.HTTPError, ValueError) as error:
        raise DataJudError("DataJud indisponível.") from error


def movements(body):
    """Movimentos ordenados por data, como {data, nome}."""
    hits = (body.get("hits") or {}).get("hits") or []
    source = hits[0].get("_source", {}) if hits else {}
    out = []
    for item in source.get("movimentos") or []:
        if isinstance(item, dict):
            out.append({"data": str(item.get("dataHora", "")), "nome": str(item.get("nome", ""))})
    return sorted(out, key=lambda move: move["data"])


def _source(body):
    """Registro do processo na resposta: `hits.hits[0]._source`, ou o próprio objeto. None sem resultado."""
    if not isinstance(body, dict):
        return None
    if isinstance(body.get("hits"), dict):
        hits = body["hits"].get("hits") or []
        source = hits[0].get("_source") if hits and isinstance(hits[0], dict) else None
        return source if isinstance(source, dict) else None
    return body if "numeroProcesso" in body else None


def day_iso(value):
    """Data AAAA-MM-DD a partir de ISO ("2025-01-20T...") ou AAAAMMDDhhmmss; None se não for data."""
    digits = re.sub(r"\D", "", str(value or ""))[:8]
    if len(digits) != 8:
        return None
    try:
        return date.fromisoformat(f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}").isoformat()
    except ValueError:
        return None


def _name(value):
    text = value.get("nome") if isinstance(value, dict) else value
    return str(text).strip() if text not in (None, "") else None


def case_data(body):
    """Dados do processo para o pré-cadastro: classe, assuntos, vara, distribuição, grau, sigilo e movimentos.
    Campo ausente vira None. Sem resultado, None."""
    source = _source(body)
    if source is None:
        return None
    moves = [m for m in source.get("movimentos") or [] if isinstance(m, dict)]
    last = max(moves, key=lambda m: str(m.get("dataHora", ""))) if moves else None
    secret = source.get("nivelSigilo")
    return {"classe": _name(source.get("classe")),
            "subjects": [n for n in (_name(a) for a in source.get("assuntos") or []) if n],
            "court_unit": _name(source.get("orgaoJulgador")),
            "filed": day_iso(source.get("dataAjuizamento")),
            "degree": _name(source.get("grau")),
            "secret_level": int(secret) if isinstance(secret, int) else None,
            "movements": len(moves),
            "last_movement": {"date": day_iso(last.get("dataHora")), "name": _name(last.get("nome"))} if last else None}


def new_movements(known, current):
    seen = {(move["data"], move["nome"]) for move in known}
    return [move for move in current if (move["data"], move["nome"]) not in seen]


def blocked():
    """Motivo do bloqueio da consulta, ou None se ela pode sair."""
    if not governance.approved("datajud"):
        return "O provedor DataJud não está em LEXGRAPH_APPROVED_PROVIDERS."
    if not api_key():
        return "DATAJUD_API_KEY não configurada."
    return None
