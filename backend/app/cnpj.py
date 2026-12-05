"""Situação cadastral das partes empresariais pela BrasilAPI (espelho público dos dados do CNPJ na Receita Federal).

Consulta o CNPJ de cada parte com dígitos verificadores válidos e guarda a situação na sala: ATIVA, BAIXADA, INAPTA,
SUSPENSA ou NULA. Situação irregular vira alerta, porque muda a negociação e a execução contra a parte. Exige o
provedor `brasilapi` em `LEXGRAPH_APPROVED_PROVIDERS`. A requisição leva só o CNPJ, que é público: nenhum dado de
pessoa física sai, e CPF nunca é consultado aqui.
"""
import re

import httpx

from . import governance

ENDPOINT = "https://brasilapi.com.br/api/cnpj/v1/{cnpj}"
# Situação na Receita -> nível do alerta. ATIVA não gera alerta.
IRREGULAR = {"BAIXADA": "alta", "NULA": "alta", "INAPTA": "média", "SUSPENSA": "média"}
MAX_PER_REQUEST = 10


class CnpjError(Exception):
    pass


def digits(value):
    return re.sub(r"\D", "", str(value or ""))


def blocked():
    """Motivo do bloqueio da consulta, ou None se ela pode sair."""
    if not governance.approved("brasilapi"):
        return "O provedor BrasilAPI não está em LEXGRAPH_APPROVED_PROVIDERS."
    return None


def fetch(cnpj):
    """Dados cadastrais brutos do CNPJ. Levanta CnpjError com motivo legível."""
    try:
        response = httpx.get(ENDPOINT.format(cnpj=cnpj), headers={"Accept": "application/json"}, timeout=15)
        if response.status_code == 404:
            raise CnpjError("CNPJ não encontrado na base pública.")
        response.raise_for_status()
        body = response.json()
    except CnpjError:
        raise
    except httpx.HTTPStatusError as error:
        raise CnpjError(f"BrasilAPI respondeu HTTP {error.response.status_code}.") from error
    except (httpx.HTTPError, ValueError) as error:
        raise CnpjError("BrasilAPI indisponível.") from error
    if not isinstance(body, dict):
        raise CnpjError("Resposta inesperada da BrasilAPI.")
    return body


def check_result(body, cnpj, checked):
    """Resumo gravado na sala: situação em maiúsculas, razão social, data da situação e data da consulta."""
    situation = str(body.get("descricao_situacao_cadastral") or "").strip().upper() or None
    return {"cnpj": cnpj, "situacao": situation, "razao_social": body.get("razao_social") or None,
            "data_situacao": body.get("data_situacao_cadastral") or None, "checked": checked}


def alerts(checks, parties):
    """Alertas das partes com situação irregular. O nome vem da ficha da sala; a razão social, se faltar."""
    names = {digits(p.get("cnpj")): p.get("name") for p in parties if digits(p.get("cnpj"))}
    out = []
    for cnpj, check in sorted(checks.items()):
        level = IRREGULAR.get(check.get("situacao"))
        if not level:
            continue
        name = names.get(cnpj) or check.get("razao_social") or cnpj
        out.append({"level": level, "kind": "cnpj_irregular", "documents": [],
                    "title": f"{name}: situação {check['situacao'].lower()} na Receita",
                    "detail": f"Consulta em {check['checked']} (BrasilAPI). Confira antes de negociar ou de executar contra a parte."})
    return out
