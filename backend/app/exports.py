"""Documentos exportáveis em DOCX.

- Parecer: verificações, evidências e fontes LEX citadas, com a data de referência.
- Redline: texto vigente da cláusula e texto sugerido a partir da política, com as diferenças marcadas
  (vermelho riscado para o que sai, azul sublinhado para o que entra).
- Roteiro de audiência: a simulação gravada (teses, roteiro, perguntas do juiz, pontos fracos e contra-argumentos),
  com as fontes de cada item. Lê só a simulação: não chama IA nem rede.
- Quadro de teses: o quadro da sala (`arguments.board`), com colunas por lado do cliente ou teses por polo, citações,
  provas e motivos. Lê só o quadro: não chama IA nem rede.
- Relatório da sala: ficha, situação, prazos abertos e pendências da sala, lidos de `processes.situation`,
  `processes.pendencias` e `tasks.tasks_of`. Não chama IA nem rede.

Os textos saem do registro da revisão, não de nova geração. Os documentos são rascunhos para o responsável:
não substituem a análise jurídica nem a assinatura.
"""
import difflib
import io

from docx import Document
from docx.shared import Pt, RGBColor


def _bytes(document):
    document.core_properties.author = "LexGraph"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def opinion(title, contract, findings, sources, reference_date):
    document = Document()
    document.add_heading(title, level=1)
    document.add_paragraph(f"Contrato {contract['id']} · {contract['supplier']} · versão {contract['current']}")
    document.add_paragraph(f"Data de referência: {reference_date}. Rascunho para revisão do responsável.")
    document.add_heading("Verificações", level=2)
    table = document.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    for cell, label in zip(table.rows[0].cells, ("Regra", "Situação", "Explicação", "Evidências")):
        cell.text = label
    for finding in findings:
        cited = sorted({f"{e['document']} {e['section']}" for e in finding["evidences"]})
        cells = table.add_row().cells
        for cell, value in zip(cells, (finding["name"], finding["status"], finding["explanation"], "; ".join(cited))):
            cell.text = str(value or "")
    document.add_heading("Fontes citadas", level=2)
    for source in sources:
        document.add_paragraph(f"{source['id']} · {source['title']} · {source['status']}")
    return _bytes(document)


def _run(paragraph, text, *, strike=False, underline=False, color=None):
    run = paragraph.add_run(text)
    run.font.size = Pt(11)
    run.font.strike = strike
    run.font.underline = underline
    if color:
        run.font.color.rgb = RGBColor(*color)
    return run


def redline(title, section, original, suggested):
    document = Document()
    document.add_heading(title, level=1)
    document.add_paragraph(f"Seção {section}. Vermelho riscado: texto a retirar. Azul sublinhado: texto sugerido "
                           "a partir da política vigente.")
    paragraph = document.add_paragraph()
    before, after = original.split(), suggested.split()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after).get_opcodes():
        if tag == "equal":
            _run(paragraph, " ".join(before[i1:i2]) + " ")
            continue
        if tag in ("delete", "replace"):
            _run(paragraph, " ".join(before[i1:i2]) + " ", strike=True, color=(0xB0, 0x1E, 0x1E))
        if tag in ("insert", "replace"):
            _run(paragraph, " ".join(after[j1:j2]) + " ", underline=True, color=(0x1F, 0x4E, 0xA8))
    return _bytes(document)


HEARING_FOOTER = "Simulação para treino, não parecer. Não prevê o resultado nem substitui a análise do advogado."
SYNTHETIC = "Dados sintéticos."
UNAVAILABLE_STEP = "Etapa indisponível."
EMPTY_STEP = "Nenhum item neste bloco."
NO_SOURCE = "Hipótese do modelo, sem fonte nas peças."


def _sources(ids, titles):
    """Fontes de um item: o título da peça; sem título (fonte do acervo, LEX-n), o próprio ID."""
    labels = list(dict.fromkeys(titles.get(i, i) for i in ids))
    return "Fontes: " + "; ".join(labels) if labels else "Sem fonte."


def _items(document, value):
    """Itens de um passo. Passo indisponível e bloco vazio viram uma linha de aviso."""
    if not isinstance(value, list):
        document.add_paragraph(UNAVAILABLE_STEP)
        return []
    if not value:
        document.add_paragraph(EMPTY_STEP)
    return value


def hearing_script(room, simulation, titles):
    """Roteiro da audiência a partir da simulação gravada: sala, data e teses escolhidas; depois os quatro blocos da
    tela (Roteiro, Perguntas do juiz, Pontos fracos e lacunas, Contra-argumentos) e, por último, as hipóteses sem fonte.
    `titles` mapeia o ID de cada peça da sala para o título. Rodapé: simulação para treino; em sala sintética, também
    'Dados sintéticos.'"""
    dossier, result = simulation["dossier"], simulation["result"]
    theses, por_tese = dossier["theses"], result["por_tese"]
    texts = {thesis["id"]: thesis["text"] for thesis in theses}
    document = Document()
    document.add_heading("Roteiro de audiência", level=1)
    date = "/".join(reversed(simulation["date"].split("-")))
    document.add_paragraph(f"Sala {room.get('number') or 'sem número CNJ'} · {room.get('title', '')} · simulação de {date}.")
    document.add_paragraph(f"Cliente: {dossier['client']}. Parte contrária: {dossier['adversary']}.")
    document.add_heading("Teses escolhidas", level=2)
    for thesis in theses:
        if thesis.get("status") == "rascunho":
            document.add_paragraph(f"Tese em rascunho: {thesis['text']}", style="List Bullet")
        else:
            document.add_paragraph(f"{thesis['text']} ({thesis['kind']}, {thesis['side']})", style="List Bullet")

    document.add_heading("Roteiro", level=2)
    for item in _items(document, result["roteiro"]):
        document.add_paragraph().add_run(item["tema"]).bold = True
        if item.get("pontos"):
            document.add_paragraph("Pontos: " + "; ".join(item["pontos"]), style="List Bullet")
        if item.get("teses"):
            document.add_paragraph("Teses: " + "; ".join(texts.get(t, t) for t in item["teses"]), style="List Bullet")
        document.add_paragraph(_sources(item.get("fontes", []), titles))

    document.add_heading("Perguntas do juiz", level=2)
    for thesis in theses:
        document.add_heading(thesis["text"], level=3)
        for question in _items(document, por_tese[thesis["id"]]["perguntas"]):
            document.add_paragraph(f"Para {question['para']}: {question['texto']}", style="List Bullet")
            if question.get("motivo"):
                document.add_paragraph(f"Motivo: {question['motivo']}")
            document.add_paragraph(_sources(question.get("fontes", []), titles))

    document.add_heading("Pontos fracos e lacunas", level=2)
    for theme in _items(document, result["temas_sem_prova"]):
        document.add_paragraph(f"Tema sem prova: {theme['texto']}. {_sources(theme.get('fontes', []), titles)}",
                               style="List Bullet")
    for thesis in theses:
        block = por_tese[thesis["id"]]
        document.add_heading(thesis["text"], level=3)
        for weak in dossier["weaknesses"].get(thesis["id"], []):
            document.add_paragraph(f"{weak['label']}: {weak['detail']}", style="List Bullet")
        for point in _items(document, block["pontos_fracos"]):
            document.add_paragraph(f"Ponto fraco: {point['texto']}. {_sources(point.get('fontes', []), titles)}",
                                   style="List Bullet")
        for gap in _items(document, block["lacunas"]):
            document.add_paragraph(f"Lacuna: {gap['texto']}", style="List Bullet")

    document.add_heading("Contra-argumentos", level=2)
    for thesis in theses:
        block = por_tese[thesis["id"]]
        document.add_heading(thesis["text"], level=3)
        attacks = _items(document, block["contra_argumentos"])
        answers = _items(document, block["respostas"])
        for attack in attacks:
            document.add_paragraph(f"{attack['texto']}. {_sources(attack.get('fontes', []), titles)}",
                                   style="List Bullet")
            for answer in answers:
                if answer.get("contra") == attack["texto"]:
                    document.add_paragraph(f"Resposta sugerida: {answer['texto']}. "
                                           f"{_sources(answer.get('fontes', []), titles)}")
        attacked = {attack["texto"] for attack in attacks}
        for answer in answers:
            if answer.get("contra") not in attacked:
                document.add_paragraph(f"Resposta sugerida a \"{answer.get('contra', '')}\": {answer['texto']}. "
                                       f"{_sources(answer.get('fontes', []), titles)}")

    leftovers = [*result.get("sem_fonte", []), *(item for block in por_tese.values() for item in block.get("sem_fonte", []))]
    if leftovers:
        document.add_heading("Hipóteses sem fonte", level=2)
        document.add_paragraph(NO_SOURCE)
        for item in leftovers:
            document.add_paragraph(item.get("texto") or item.get("tema", ""), style="List Bullet")

    footer = document.sections[0].footer
    footer.is_linked_to_previous = False
    footer.paragraphs[0].text = " ".join([HEARING_FOOTER, *([SYNTHETIC] if room.get("synthetic") else [])])
    return _bytes(document)


BOARD_FOOTER = "Rascunho para revisão do advogado. Não substitui a análise jurídica."
BOARD_COLUMNS = (("favor", "A favor"), ("contra", "Contra"), ("em_disputa", "Em disputa"), ("sem_resposta", "Sem resposta"))
BOARD_SIDES = ("Polo ativo", "Polo passivo")
EMPTY_COLUMN = "Nenhuma tese nesta coluna."
EMPTY_SIDE = "Nenhuma tese confirmada neste polo."


def _thesis(document, arg, reasons, titles):
    """Uma tese do quadro: texto, tipo, status, citações, provas e, nas colunas, os motivos."""
    document.add_paragraph().add_run(arg["text"]).bold = True
    document.add_paragraph(f"Tipo: {arg['kind']}. Status: {arg['status']}.")
    citations = arg.get("citations") or []
    document.add_paragraph("Citações: " + ("; ".join(citations) if citations else "nenhuma."))
    proofs = arg.get("evidence") or []
    if not proofs:
        document.add_paragraph("Provas: nenhuma indicada.")
    for proof in proofs:
        piece = titles.get(proof["document"], proof["document"])
        document.add_paragraph(f"Prova: {piece}, {proof['section']}: {proof['excerpt']}", style="List Bullet")
    for reason in reasons or []:
        document.add_paragraph(f"Motivo: {reason}", style="List Bullet")


def theses_board(room, board, titles, reference_date):
    """Quadro de teses a partir de `arguments.board`, a mesma fonte da tela. Com lado do cliente, as colunas a favor,
    contra, em disputa e sem resposta, cada tese com os motivos da coluna. Sem lado do cliente, as teses por polo.
    Propostas não confirmadas não entram: `board` já as deixa de fora. `titles` mapeia o ID de cada peça para o título.
    Rodapé: em sala sintética, também 'Dados sintéticos.'"""
    client = board.get("client")
    document = Document()
    document.add_heading("Quadro de teses", level=1)
    document.add_paragraph(f"Sala {room.get('number') or 'sem número CNJ'} · {room.get('title', '')}.")
    date = "/".join(reversed(reference_date.split("-")))
    document.add_paragraph(f"Data: {date}. Lado do cliente: {client or 'não definido'}.")
    if board.get("notice"):
        document.add_paragraph(board["notice"])
    if client:
        for key, heading in BOARD_COLUMNS:
            document.add_heading(heading, level=2)
            entries = board["columns"][key]
            if not entries:
                document.add_paragraph(EMPTY_COLUMN)
            for entry in entries:
                _thesis(document, entry["argument"], entry["reasons"], titles)
    else:
        for side in BOARD_SIDES:
            document.add_heading(side, level=2)
            theses = board["by_side"][side]
            if not theses:
                document.add_paragraph(EMPTY_SIDE)
            for arg in theses:
                _thesis(document, arg, None, titles)

    footer = document.sections[0].footer
    footer.is_linked_to_previous = False
    footer.paragraphs[0].text = " ".join([BOARD_FOOTER, *([SYNTHETIC] if room.get("synthetic") else [])])
    return _bytes(document)


REPORT_FOOTER = "Rascunho para revisão do advogado. Não substitui a análise jurídica."
REPORT_EMPTY = "Nada pendente."
PARTY_SIDES = ("Polo ativo", "Polo passivo")


def _br(iso):
    """Data ISO (AAAA-MM-DD) em dd/mm/aaaa."""
    return "/".join(reversed(iso.split("-")))


def _parties(document, parties):
    """Partes por polo: os dois polos do processo primeiro, depois qualquer outro polo presente."""
    sides = [*PARTY_SIDES, *dict.fromkeys(p.get("side") for p in parties if p.get("side") not in PARTY_SIDES)]
    for side in sides:
        names = [p["name"] + (" (cliente)" if p.get("client") else "") for p in parties if p.get("side") == side]
        document.add_paragraph(f"{side}: {'; '.join(names) + '.' if names else 'nenhuma parte cadastrada.'}")


def _situation(document, situated):
    """Faixa de situação: o que `processes.situation` devolve, em frases."""
    document.add_paragraph(f"Fase: {situated.get('phase') or 'não definida'}.")
    hint = situated.get("phase_hint")
    if hint:
        document.add_paragraph(f"Sugestão de fase: {hint['phase']}. {hint['reason']}.")
    task = situated.get("next_task")
    if task:
        late = " (vencido)" if task.get("overdue") else ""
        document.add_paragraph(f"Próximo prazo: {task['title']}, vencimento {_br(task['due'])}{late}.")
    else:
        document.add_paragraph("Próximo prazo: nenhum em curso.")
    last = situated.get("last_event")
    if last:
        document.add_paragraph(f"Último andamento: {_br(last['date'])} · {last['text']}.")
    else:
        document.add_paragraph("Último andamento: nenhum registrado.")
    theses = situated.get("theses")
    if theses:
        document.add_paragraph(f"Teses: a favor {theses['favor']}, contra {theses['contra']}, sem resposta "
                               f"{theses['sem_resposta']}, em disputa {theses['em_disputa']}.")
    else:
        document.add_paragraph("Teses: defina o lado do cliente para contar as colunas.")
    proposals = situated["proposals"]
    document.add_paragraph(f"Propostas a confirmar: {proposals['tasks']} tarefa(s) e {proposals['arguments']} tese(s).")


def _open_tasks(document, tasks, names):
    """Tarefas abertas, na ordem de `tasks.tasks_of` (por vencimento). Cada uma com data e responsável."""
    open_tasks = [t for t in tasks if t.get("status") == "aberta"]
    if not open_tasks:
        document.add_paragraph(REPORT_EMPTY)
    for task in open_tasks:
        due = _br(task["due"]) if task.get("due") else "sem vencimento"
        late = " (vencido)" if task.get("overdue") else ""
        owner = task.get("owner")
        who = names.get(owner, owner) if owner else "sem responsável"
        document.add_paragraph(f"{due}{late}: {task['title']}. Responsável: {who}.", style="List Bullet")


def _pendencias(document, pendencias):
    """Pendências da sala: rótulo e contagem, como em `processes.pendencias`."""
    if not pendencias:
        document.add_paragraph(REPORT_EMPTY)
    for item in pendencias:
        document.add_paragraph(f"{item['label']}: {item['count']}.", style="List Bullet")


def room_report(room, situated, pendencias, tasks, names, reference_date):
    """Relatório da sala com quatro seções: Ficha, Situação, Prazos abertos e Pendências. Os dados vêm de
    `processes.situation`, `processes.pendencias` e `tasks.tasks_of`; `names` mapeia o ID do responsável ao nome.
    Seção sem itens mostra 'Nada pendente.'. Rodapé: rascunho; em sala sintética, também 'Dados sintéticos.'"""
    document = Document()
    document.add_heading("Relatório da sala", level=1)
    document.add_paragraph(f"Sala {room.get('number') or 'sem número CNJ'} · {room.get('title', '')}.")
    client = (room.get("client") or {}).get("side")
    document.add_paragraph(f"Data: {_br(reference_date)}. Lado do cliente: {client or 'não definido'}.")
    document.add_heading("Ficha", level=2)
    classe = room.get("classe") or (room.get("profile") or {}).get("classe")
    document.add_paragraph(f"Classe: {classe or 'não informada'}.")
    document.add_paragraph(f"Tribunal: {room.get('court') or 'não informado'}.")
    _parties(document, room.get("parties") or [])
    document.add_heading("Situação", level=2)
    _situation(document, situated)
    document.add_heading("Prazos abertos", level=2)
    _open_tasks(document, tasks, names)
    document.add_heading("Pendências", level=2)
    _pendencias(document, pendencias)

    footer = document.sections[0].footer
    footer.is_linked_to_previous = False
    footer.paragraphs[0].text = " ".join([REPORT_FOOTER, *([SYNTHETIC] if room.get("synthetic") else [])])
    return _bytes(document)
