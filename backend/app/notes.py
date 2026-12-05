"""Notas da equipe sobre a sala (fase 4). Nota fica fora da IA a menos que `ai` esteja marcado: só então o texto entra
em `notas_da_equipe` nas análises e no chat. Editar ou apagar cabe ao autor e a quem tem `process:all`."""
from uuid import uuid4

from . import permissions
from .store import today

MAX_TEXT = 4000


def list_for(s, record):
    rows = [{"id": n["id"], **{k: v for k, v in n.items() if k != "id"}} for n in s.all("case_notes")
            if n.get("process") == record["id"]]
    return sorted(rows, key=lambda n: (n["date"], n["id"]), reverse=True)


def for_ai(s, record):
    """Notas que a equipe liberou para a IA, com o trecho a que se referem."""
    return [{"texto": n["text"], "documento": n.get("document"), "secao": n.get("section"),
             "argumento": n.get("argument"), "autor": n["actor"], "data": n["date"]}
            for n in list_for(s, record) if n.get("ai")]


def create(s, record, actor, *, text, document=None, section=None, argument=None, ai=False):
    note_id = "NOTE-" + uuid4().hex[:12]
    row = {"process": record["id"], "document": document, "section": section, "argument": argument,
           "text": text.strip()[:MAX_TEXT], "ai": bool(ai), "actor": actor, "date": today()}
    s.put("case_notes", note_id, **row)
    s.audit("Nota criada", record["id"], actor, "IA" if ai else "sem IA")
    return {"id": note_id, **row}


def can_edit(actor, note):
    return note["actor"] == actor or "process:all" in permissions.permissions(actor)


def update(s, record, note, changes, actor):
    row = {k: v for k, v in note.items() if k != "id"}
    merged = {**row, **changes}
    if "text" in changes and changes["text"] is not None:
        merged["text"] = changes["text"].strip()[:MAX_TEXT]
    if "ai" in changes and changes["ai"] is None:
        merged["ai"] = row["ai"]
    s.put("case_notes", note["id"], **merged)
    s.audit("Nota alterada", record["id"], actor, "IA" if merged["ai"] else "sem IA")
    return {"id": note["id"], **merged}


def remove(s, record, note, actor):
    s.drop("case_notes", note["id"])
    s.audit("Nota removida", record["id"], actor, "")
