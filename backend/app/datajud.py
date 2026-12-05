"""Monitor de processos pela API pública do DataJud (CNJ).

Consulta o número CNJ no tribunal de origem e compara os movimentos com os já registrados no processo. Exige a
chave pública do DataJud em `DATAJUD_API_KEY` (cadastro no portal do CNJ) e o provedor `datajud` em
`LEXGRAPH_APPROVED_PROVIDERS`. A requisição leva apenas o número do processo, que é público.
"""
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
