"""Documentos exportáveis em DOCX.

- Parecer: verificações, evidências e fontes LEX citadas, com a data de referência.
- Redline: texto vigente da cláusula e texto sugerido a partir da política, com as diferenças marcadas
  (vermelho riscado para o que sai, azul sublinhado para o que entra).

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
