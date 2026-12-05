"""Tarefas e prazos da sala (fase 4). Com início e quantidade, o vencimento sai da regra do CPC em `prazos`. Há quatro
origens de propostas: movimentos do DataJud (intimação, publicação e citação), prazos das decisões (peças de juízo),
o quadro de argumentos, que cria tarefa à mão, e os itens de Próximos passos de uma análise. Tarefa aberta que vence
em até cinco dias úteis gera aviso no webhook, sem nome de parte."""
import re
from datetime import date
from uuid import uuid4

from . import notify, prazos, processes as cases
from .store import normalize, today

UNITS = ("dias úteis", "dias corridos")
KINDS = ("prazo", "tarefa")
STATUSES = ("proposta", "aberta", "concluída", "cancelada")
ORIGIN_TYPES = ("movimento", "argumento", "decisão", "manual", "analise")
MOVEMENT_WORDS = ("intima", "publica", "citacao")
DECISION_UNITS = {"dias úteis": "dias úteis", "dias": "dias úteis", "dias corridos": "dias corridos"}
SOON_BUSINESS_DAYS = 5
MAX_AMOUNT = 3650
ANALYSIS_TITLE_LIMIT = 160
NUMBERED_ITEM = re.compile(r"^\s*\d{1,2}[.)]\s+(.*)$")
MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
MARKDOWN_MARK = re.compile(r"\*+|`|(?<!\w)_+|_+(?!\w)")


class TaskError(Exception):
    """Recusa de regra de tarefa, com o status HTTP que a API devolve."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def check(start, amount, unit, status=None, kind=None):
    if start is not None:
        try:
            date.fromisoformat(start)
        except ValueError as error:
            raise TaskError(422, "Data de início inválida.") from error
    if amount is not None and not 1 <= amount <= MAX_AMOUNT:
        raise TaskError(422, f"Quantidade de dias entre 1 e {MAX_AMOUNT}.")
    if unit is not None and unit not in UNITS:
        raise TaskError(422, "Unidade de prazo: use dias úteis ou dias corridos.")
    if status is not None and status not in STATUSES:
        raise TaskError(422, "Situação de tarefa desconhecida.")
    if kind is not None and kind not in KINDS:
        raise TaskError(422, "Tipo de tarefa desconhecido.")


def due_of(start, amount, unit, court):
    """Vencimento e explicação da contagem, quando há início, quantidade e unidade."""
    if not start or not amount or not unit:
        return None, None
    computed = prazos.deadline(date.fromisoformat(start), amount, unit, court)
    return computed["vencimento"], computed


def create(s, record, actor, *, title, kind="tarefa", start=None, amount=None, unit=None, owner=None,
           origin=None, status="aberta"):
    origin = origin or {"type": "manual", "ref": None}
    if origin["type"] not in ORIGIN_TYPES:
        raise TaskError(422, "Origem de tarefa desconhecida.")
    if amount is not None and unit is None:
        unit = "dias úteis"
    check(start, amount, unit, status, kind)
    due, computed = due_of(start, amount, unit, record.get("court"))
    task_id = "TSK-" + uuid4().hex[:12]
    row = {"process": record["id"], "title": (title or "").strip()[:200] or "Tarefa", "kind": kind, "start": start,
           "amount": amount, "unit": unit, "due": due, "computed": computed, "origin": origin, "owner": owner,
           "status": status, "created": today(), "actor": actor}
    s.put("case_tasks", task_id, **row)
    s.audit("Tarefa criada", record["id"], actor, row["title"])
    soon(s, record, {"id": task_id, **row})
    return {"id": task_id, **row}


def update(s, record, task, changes, actor):
    """Alterações de uma tarefa. Mudar início, quantidade ou unidade recalcula o vencimento e a explicação."""
    check(changes.get("start"), changes.get("amount"), changes.get("unit"), changes.get("status"), changes.get("kind"))
    row = {k: v for k, v in task.items() if k != "id"}
    merged = {**row, **changes}
    if "title" in changes:
        merged["title"] = (changes["title"] or "").strip()[:200] or row["title"]
    if {"start", "amount", "unit"} & changes.keys():
        if merged.get("amount") is not None and merged.get("unit") is None:
            merged["unit"] = "dias úteis"
        merged["due"], merged["computed"] = due_of(merged.get("start"), merged.get("amount"), merged.get("unit"),
                                                    record.get("court"))
    s.put("case_tasks", task["id"], **merged)
    s.audit("Tarefa alterada", record["id"], actor, merged["title"])
    result = {"id": task["id"], **merged}
    soon(s, record, result)
    return result


def remove(s, record, task, actor):
    s.drop("case_tasks", task["id"])
    s.audit("Tarefa removida", record["id"], actor, task.get("title", ""))


def horizon(court):
    """Último dia do aviso: cinco dias úteis a partir da data de referência."""
    return prazos.add_business(date.fromisoformat(today()), SOON_BUSINESS_DAYS, court).isoformat()


def tasks_of(s, record):
    """Tarefas da sala, com vencimento primeiro, do mais próximo ao mais distante. `overdue` e `soon` dizem se a
    tarefa aberta está vencida ou vence até o horizonte do aviso; a interface usa essas marcas, sem recalcular."""
    limit, reference = horizon(record.get("court")), today()
    rows = []
    for t in s.all("case_tasks"):
        if t.get("process") != record["id"]:
            continue
        open_due = t.get("status") == "aberta" and bool(t.get("due"))
        rows.append({"id": t["id"], **{k: v for k, v in t.items() if k != "id"},
                     "overdue": bool(open_due and t["due"] < reference),
                     "soon": bool(open_due and t["due"] <= limit)})
    return sorted(rows, key=lambda t: (t.get("due") is None, t.get("due") or "", t["id"]))


AGENDA_BANDS = ("vencidas", "hoje", "proximos", "depois", "sem_vencimento")


def band(task, reference):
    """Faixa da agenda de uma tarefa aberta: vencidas, hoje, próximos (até o horizonte do aviso), depois ou sem
    vencimento. Usa as marcas `overdue` e `soon` de `tasks_of`."""
    if task.get("overdue"):
        return "vencidas"
    if task.get("due") == reference:
        return "hoje"
    if task.get("soon"):
        return "proximos"
    if task.get("due"):
        return "depois"
    return "sem_vencimento"


def agenda(s, actor, mine=False):
    """Agenda do escritório: tarefas abertas de todas as salas que o ator vê, por vencimento (sem vencimento no fim).
    Cada item traz a faixa (`band`) e os dados da sala. `mine` mantém só as tarefas em que o ator é o responsável.
    Não grava nada e não usa IA."""
    reference, items = today(), []
    for record in s.all("processes"):
        if not cases.can_see(record, actor):
            continue
        for task in tasks_of(s, record):
            if task.get("status") != "aberta" or (mine and task.get("owner") != actor):
                continue
            items.append({**task, "process_number": record.get("number"), "process_title": record.get("title"),
                          "band": band(task, reference)})
    items.sort(key=lambda t: (t.get("due") is None, t.get("due") or "", t["id"]))
    counts = {name: sum(1 for item in items if item["band"] == name) for name in AGENDA_BANDS}
    return {"items": items, "counts": counts}


def soon(s, record, task):
    """Aviso de vencimento: tarefa aberta que vence em até cinco dias úteis. A mensagem traz o número do processo,
    o título da tarefa e o vencimento; nunca o nome das partes."""
    if task.get("status") != "aberta" or not task.get("due"):
        return
    limit = prazos.add_business(date.fromisoformat(today()), SOON_BUSINESS_DAYS, record.get("court")).isoformat()
    if task["due"] > limit:
        return
    where = f"Processo {record['number']}" if record.get("number") else "Sala do processo"
    notify.enqueue(s, f"{where}: tarefa “{task['title']}”, vencimento em {task['due']}.")


def soon_all(s, record):
    """Reavalia as tarefas abertas da sala, depois de uma sincronização com o DataJud."""
    for task in tasks_of(s, record):
        soon(s, record, task)


def suggest(s, record):
    """Propostas automáticas a partir das peças de juízo: um prazo por item de `deadlines`, com início na data de
    protocolo da peça. Idempotente pela origem; a proposta de peça removida dos autos vira cancelada."""
    existing = [t for t in s.all("case_tasks") if t.get("process") == record["id"]]
    docs = set(record.get("documents", []))
    for task in existing:
        origin = task.get("origin") or {}
        if origin.get("type") == "decisão" and task["status"] == "proposta" and origin["ref"].split(":")[0] not in docs:
            s.put("case_tasks", task["id"], **{**{k: v for k, v in task.items() if k != "id"}, "status": "cancelada"})
    known = {(t.get("origin") or {}).get("ref") for t in existing if (t.get("origin") or {}).get("type") == "decisão"}
    # A ordem do prazo é por peça: incluir outra peça no processo não muda a referência da proposta já feita.
    position = {}
    for item in record.get("deadlines", []):
        doc = s.get("documents", item.get("document") or "")
        index = position.get(item.get("document"), 0)
        position[item.get("document")] = index + 1
        unit = DECISION_UNITS.get((item.get("unit") or "").lower())
        if not doc or unit is None or (doc.get("metadata") or {}).get("side") != "Juízo":
            continue
        ref = f"{doc['id']}:{index}"
        if ref in known:
            continue
        filed = (doc.get("metadata") or {}).get("filed")
        try:
            create(s, record, "sistema", title="Prazo da decisão: " + (item.get("text") or "")[:160], kind="prazo",
                   start=filed, amount=item["amount"], unit=unit, origin={"type": "decisão", "ref": ref}, status="proposta")
        except TaskError:
            continue  # data de protocolo ausente ou fora do formato ISO: a sugestão não entra


def from_movements(s, record, fresh):
    """Uma proposta de prazo por movimento novo de intimação, publicação ou citação. A pessoa informa o prazo."""
    known = {(t.get("origin") or {}).get("ref") for t in s.all("case_tasks") if t.get("process") == record["id"]
             and (t.get("origin") or {}).get("type") == "movimento"}
    for move in fresh:
        name = normalize(move["nome"])
        if not any(word in name for word in MOVEMENT_WORDS):
            continue
        ref = f"{move['data']}|{move['nome']}"
        if ref in known:
            continue
        try:
            create(s, record, "sistema", title=f"Prazo a partir de: {move['nome']}", kind="prazo", start=move["data"][:10],
                   origin={"type": "movimento", "ref": ref}, status="proposta")
        except TaskError:
            continue  # data de movimento fora do formato ISO: a proposta fica para revisão manual


def analysis_items(answer):
    """Itens da lista numerada da resposta: linhas que começam com `1.` ou `1)`. Devolve o texto de cada item, sem
    marcação markdown, com até 160 caracteres, na ordem da resposta."""
    items = []
    for line in (answer or "").splitlines():
        match = NUMBERED_ITEM.match(line)
        if not match:
            continue
        text = MARKDOWN_MARK.sub("", MARKDOWN_LINK.sub(r"\1", match.group(1)))
        text = " ".join(text.split())[:ANALYSIS_TITLE_LIMIT].strip()
        if text:
            items.append(text)
    return items


def from_analysis(s, record, analysis, actor):
    """Uma proposta de tarefa por item numerado da análise de Próximos passos (modo `providencias`). A origem é
    `analise`, com a referência `<análise>:<n>`. Repetir a chamada não duplica: itens já propostos ficam de fora.
    Devolve só as propostas criadas nesta chamada. Não abre tarefa e não usa IA."""
    if analysis.get("mode") != "providencias":
        raise TaskError(409, "Só a análise de Próximos passos vira propostas de tarefa.")
    items = analysis_items((analysis.get("result") or {}).get("answer"))
    if not items:
        raise TaskError(409, "A análise não tem lista numerada de próximos passos.")
    known = {(t.get("origin") or {}).get("ref") for t in s.all("case_tasks") if t.get("process") == record["id"]
             and (t.get("origin") or {}).get("type") == "analise"}
    created = []
    for number, text in enumerate(items, start=1):
        ref = f"{analysis['id']}:{number}"
        if ref in known:
            continue
        created.append(create(s, record, actor, title=text, kind="tarefa", origin={"type": "analise", "ref": ref},
                              status="proposta"))
    return created


def rollup(tasks, reference):
    """Por sala: menor vencimento aberto (`next_due`) e quantidade de tarefas abertas vencidas (`overdue`)."""
    out = {}
    for task in tasks:
        if task.get("status") != "aberta":
            continue
        item = out.setdefault(task["process"], {"next_due": None, "overdue": 0})
        if task.get("due"):
            if item["next_due"] is None or task["due"] < item["next_due"]:
                item["next_due"] = task["due"]
            if task["due"] < reference:
                item["overdue"] += 1
    return out
