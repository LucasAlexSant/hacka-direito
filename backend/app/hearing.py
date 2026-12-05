"""Simulador de audiência, fase 1: dossiê e pontos fracos sem IA (`docs/specs/simulador-audiencia.md`, 3.1 e 3.2).

Não chama modelo, não grava e não usa rede. `dossier` junta as peças, as lacunas, os pontos controvertidos, as teses
escolhidas e as teses da parte contrária ligadas a elas. `weaknesses` aponta, por tese, o que a parte contrária pode
explorar. A rota (`POST /api/processes/{id}/hearing/prep`) só devolve o que este módulo calcula.
"""
from . import arguments as argslib, consistency
from .processes import JUDGE_PIECES, UploadError, meta, ordered
from .store import normalize

MAX_CHOSEN = 5
TYPICAL = ("petição inicial", "contestação", "réplica")
GROUPS = (*TYPICAL, *JUDGE_PIECES)
PROBLEM_STATES = tuple(consistency.ARTICLE_STATES.values())
NO_PIECES = "A sala ainda não tem peças. Anexe uma peça antes de simular a audiência."
NO_CLIENT = "Defina o lado do cliente para simular a audiência."
LABELS = {
    "sem_prova": "Fato sem prova apontada",
    "sem_fundamento": "Tese de direito sem dispositivo citado",
    "norma_problema": "Dispositivo com problema no acervo",
    "impugnada": "Impugnada pela parte contrária",
    "rejeitada": "Rejeitada em decisão",
    "prejudicada": "Prejudicada em decisão",
    "sem_rebate": "Ataque da parte contrária sem resposta",
}
FIELDS = ("id", "side", "kind", "text", "premises", "citations", "law", "evidence", "rebuts", "ruled", "status")


def item(code, detail):
    return {"code": code, "label": LABELS[code], "detail": detail}


def client_side(record):
    side = (record.get("client") or {}).get("side")
    return side if side in argslib.PARTY_SIDES else None


def pieces_of(s, record):
    """Peças da audiência (inicial, contestação, réplica e decisões) na ordem dos autos. `ordem` é a posição nos autos,
    a partir de 1."""
    out = []
    for position, doc in enumerate(ordered(s, record), start=1):
        info = meta(doc)
        if info.get("piece") in GROUPS:
            out.append({"id": doc["id"], "piece": info["piece"], "side": info.get("side"), "date": info.get("filed"),
                        "ordem": position, "title": doc["title"]})
    return out


def missing_of(pieces):
    """Peças típicas que a sala não tem. Decisão de qualquer tipo de juízo conta como decisão."""
    kinds = {p["piece"] for p in pieces}
    missing = [kind for kind in TYPICAL if kind not in kinds]
    if not kinds & set(JUDGE_PIECES):
        missing.append("decisão")
    return missing


def controversies_of(s, record):
    """Pontos controvertidos das peças de juízo, sem repetição (texto normalizado), com o ID da peça de origem."""
    out, seen = [], set()
    for doc in ordered(s, record):
        info = meta(doc)
        if info.get("piece") not in JUDGE_PIECES:
            continue
        for text in (info.get("extraction") or {}).get("controversies") or []:
            key = normalize(text)
            if key not in seen:
                seen.add(key)
                out.append({"texto": text, "document": doc["id"]})
    return out


def shape(arg):
    return {key: arg.get(key) for key in FIELDS}


def chosen_or_422(s, record, thesis_ids, side):
    """De 1 a 5 teses confirmadas do polo do cliente. Lista vazia, tese inexistente, não confirmada ou de outro polo: 422."""
    ids = list(dict.fromkeys(thesis_ids))
    if not ids:
        raise UploadError(422, "Escolha ao menos uma tese para simular.")
    if len(ids) > MAX_CHOSEN:
        raise UploadError(422, f"Escolha no máximo {MAX_CHOSEN} teses para simular.")
    by_id = {a["id"]: a for a in argslib.theses_of(s, record)}
    for arg_id in ids:
        arg = by_id.get(arg_id)
        if arg is None:
            raise UploadError(422, f"Tese inexistente nesta sala: {arg_id}.")
        if not arg["confirmed"]:
            raise UploadError(422, f"Tese não confirmada: {arg_id}. Confirme a tese antes de simular.")
        if arg["side"] != side:
            raise UploadError(422, f"Tese de outro polo: {arg_id}. Escolha teses do polo do cliente.")
    return ids


def dossier(s, record, thesis_ids):
    """Dossiê da audiência (3.1), sem IA e sem gravar. Recusas: 409 sem peças ou sem lado do cliente; 422 na escolha."""
    if not record.get("documents"):
        raise UploadError(409, NO_PIECES)
    side = client_side(record)
    if side is None:
        raise UploadError(409, NO_CLIENT)
    adversary = argslib.SIDE_OPPOSITE[side]
    ids = chosen_or_422(s, record, thesis_ids, side)
    annotated = argslib.view(s, record)
    by_id = {a["id"]: a for a in annotated}
    chosen = [by_id[arg_id] for arg_id in ids]
    chosen_ids = set(ids)
    unanswered = {t["id"] for t in argslib.quadro(s, record, unanswered=True)}
    ours = [a for a in annotated if a["confirmed"] and a["side"] == side]
    opposing = [a for a in annotated
                if a["confirmed"] and a["side"] == adversary
                and (a["id"] in unanswered or chosen_ids & set(a.get("rebuts", []))
                     or any(a["id"] in c.get("rebuts", []) for c in chosen))]
    pieces = pieces_of(s, record)
    return {"client": side, "adversary": adversary, "pieces": pieces, "missing": missing_of(pieces),
            "controversies": controversies_of(s, record), "theses": [shape(a) for a in chosen],
            "opposing": [shape(a) for a in opposing],
            "weaknesses": {arg["id"]: weaknesses(arg, opposing, ours) for arg in chosen}}


def weaknesses(arg, opposing, client_theses=None):
    """Pontos fracos de uma tese, na ordem da tabela 3.2. `opposing` são as teses da parte contrária. `client_theses`
    são as teses do cliente que podem rebater de volta; sem elas, só a própria tese conta."""
    rebutters = [o for o in opposing if arg["id"] in o.get("rebuts", [])]
    rebutter_ids = {o["id"] for o in rebutters}
    mine = client_theses if client_theses is not None else [arg]
    answered = any(rebutter_ids & set(c.get("rebuts", [])) for c in mine)
    ruling = (arg.get("ruled") or {}).get("result")
    found = []
    if arg.get("kind") == "fato" and not arg.get("evidence"):
        found.append(item("sem_prova", "Nenhuma prova indicada para o fato."))
    if arg.get("kind") in ("direito", "preliminar") and not arg.get("citations"):
        found.append(item("sem_fundamento", "Nenhum artigo, súmula ou precedente citado na tese."))
    problems = [f"{law.get('norma')}, {law.get('artigo') or 'norma inteira'}: {law.get('status')}"
                for law in arg.get("law", []) if law.get("status") in PROBLEM_STATES]
    if problems:
        found.append(item("norma_problema", "; ".join(problems)))
    if arg.get("status") == "impugnada":
        detail = ("Impugnada por: " + "; ".join(o["text"] for o in rebutters)) if rebutters \
            else "Status ajustado à mão para impugnada."
        found.append(item("impugnada", detail))
    if ruling == "rejeitada":
        found.append(item("rejeitada", "A decisão rejeitou a tese."))
    if ruling == "prejudicada":
        found.append(item("prejudicada", "A decisão julgou a tese prejudicada."))
    if rebutters and not answered:
        found.append(item("sem_rebate", "Rebatida por: " + "; ".join(o["text"] for o in rebutters)
                          + ". Nenhuma tese do cliente responde."))
    return found
