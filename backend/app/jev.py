"""Cliente do Jev (TypeSafe): perguntas tipadas sobre um estado de texto, com probabilidade e confiança.

Só é usado quando `LEXGRAPH_JEV=1`. Enviar peças a um fornecedor externo depende da política de dados
(DPA, retenção e treinamento) aprovada pelo responsável; por padrão a verificação fica desativada.
"""
import httpx

from .config import setting

ENDPOINT = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-latest"


class JevError(Exception):
    pass


def enabled():
    return setting("LEXGRAPH_JEV") == "1"


def api_key():
    return setting("TYPESAFE_API_KEY")


def ask(state, questions, key):
    """Respostas do Jev por id de pergunta. Levanta JevError com motivo legível se falhar."""
    try:
        response = httpx.post(ENDPOINT, headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                              json={"state": state, "model": MODEL, "questions": questions}, timeout=90)
        response.raise_for_status()
        return response.json()["answers"]
    except httpx.HTTPStatusError as error:
        reasons = {401: "chave inválida", 413: "texto grande demais", 429: "limite de taxa excedido",
                   529: "serviço sobrecarregado"}
        code = error.response.status_code
        raise JevError(f"Jev respondeu HTTP {code}: {reasons.get(code, 'erro na requisição')}.") from error
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise JevError(f"Jev indisponível ({type(error).__name__}).") from error
