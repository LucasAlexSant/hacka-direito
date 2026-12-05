"""Processos judiciais anexados.

Lê a peça (PDF, TXT, Markdown ou JSON da API pública do DataJud), extrai número CNJ com dígito
verificador, classe, partes, valor da causa, datas, prazos e pedidos, confere no acervo cada norma,
artigo e precedente citado e liga o processo a fornecedores, contratos e normas do grafo.
"""
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date
from math import ceil
from pathlib import PureWindowsPath
from uuid import uuid4

from . import cnpj as cnpjlib, governance, notes as notelib, permissions, prazos, tasks as tasklib
from .config import ROOT
from .context import search_sections
from .legal import CF, basis, clean, find_article, rank_articles, references, summary_text, verify
from .llm import PROMPT_VERSION
from .rules import live_rules
from .store import today, normalize, tokens

MAX_BYTES = 15 * 1024 * 1024
WORKER = ROOT / "backend" / "app" / "pdf_worker.py"
MAX_CHARS = 400_000
FORMATS = (".pdf", ".txt", ".md", ".json")
CNJ = re.compile(r"(?<![\d.])(\d{7})-?(\d{2})\.?(\d{4})\.?(\d)\.?(\d{2})\.?(\d{4})(?!\d)")
SEGMENTS = {"1": "Supremo Tribunal Federal", "2": "Conselho Nacional de Justiça", "3": "Superior Tribunal de Justiça",
            "4": "Justiça Federal", "5": "Justiça do Trabalho", "6": "Justiça Eleitoral",
            "7": "Justiça Militar da União", "8": "Justiça Estadual", "9": "Justiça Militar Estadual"}
# Ordem da tabela de tribunais do CNJ (Resolução 65/2008) para os segmentos estaduais.
UFS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SE SP TO".split()
PIECES = [("contestação", r"\bcontesta[çc][ãa]o\b"), ("réplica", r"\br[ée]plica\b"),
          ("petição inicial", r"\bpeti[çc][ãa]o\s+inicial\b|\bpropor\b.{0,60}\ba[çc][ãa]o\b|\bajuizar\b"),
          ("sentença", r"^\s*senten[çc]a\b|\bjulgo\s+(?:im)?procedente"), ("acórdão", r"\bac[óo]rd[ãa]o\b"),
          ("agravo de instrumento", r"\bagravo\s+de\s+instrumento\b"),
          ("recurso de apelação", r"\brecurso\s+de\s+apela[çc][ãa]o\b|\bapela[çc][ãa]o\s+c[íi]vel\b"),
          ("embargos de declaração", r"\bembargos\s+de\s+declara[çc][ãa]o\b"),
          ("decisão interlocutória", r"\bdecis[ãa]o\s+interlocut[óo]ria\b"), ("laudo pericial", r"\blaudo\s+pericial\b"), ("ata de audiência", r"\bata\s+de\s+audi[êe]ncia\b"),
          ("movimentação processual", r"^MOVIMENTOS$")]
CLASSES = ["Procedimento Comum Cível", "Ação de Cobrança", "Execução de Título Extrajudicial", "Ação Monitória",
           "Reclamação Trabalhista", "Mandado de Segurança", "Ação Civil Pública", "Embargos à Execução",
           "Ação de Indenização", "Ação Declaratória", "Ação de Despejo", "Busca e Apreensão", "Recuperação Judicial",
           "Cumprimento de Sentença", "Tutela Cautelar Antecedente", "Ação Rescisória", "Ação Popular"]
CLASS_LINE = re.compile(r"^[ \t*_]*classe(?:\s+processual)?[ \t*_]*[:–—-][ \t*_]*(.+?)\s*$", re.I | re.M)
ACTIVE = ("autora|autor|requerentes?|reclamante|exequente|apelante|agravante|impetrante|embargante|recorrente"
          "|demandante|polo ativo")
PASSIVE = ("réu|ré|reu|requerid[ao]s?|reclamad[ao]|executad[ao]|apelad[ao]|agravad[ao]|impetrad[ao]|embargad[ao]"
           "|recorrid[ao]|demandad[ao]|polo passivo")
PARTY = re.compile(rf"^[ \t>*_-]*(?P<role>{ACTIVE}|{PASSIVE})[ \t*_]*[:–—-][ \t*_]*(?P<name>[^\n]{{3,160}})$", re.I | re.M)
FACE = re.compile(r"\bem\s+face\s+d[eoa]s?\s+(?P<name>[^,\n]{3,120})", re.I)
QUALIFIED = re.compile(r"^(?P<name>[A-ZÀ-Ý][^,\n]{2,120}),\s*(?:pessoa\s+jur[íi]dica|sociedade|empresa|inscrit)", re.M)
CUT = re.compile(r",\s*(?:pessoa|inscrit|com sede|sediad|cnpj|cpf|brasileir|portador|representad|neste ato|por seu)"
                 r"|\s*[(–—-]\s*(?:cnpj|cpf)\b", re.I)
CNPJ = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
VALUE = re.compile(r"valor\s+da\s+causa[^R\n]{0,25}R\$\s*(?P<v>\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)", re.I)
MONTHS = {m: i for i, m in enumerate(["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
                                      "setembro", "outubro", "novembro", "dezembro"], 1)}
NUMERIC_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
LONG_DATE = re.compile(r"\b(\d{1,2})(?:º|°|o)?\s+de\s+(janeiro|fevereiro|mar[çc]o|abril|maio|junho|julho|agosto"
                       r"|setembro|outubro|novembro|dezembro)\s+de\s+(\d{4})\b", re.I)
NORM_BEFORE = re.compile(r"\b(?:lei|decreto|medida\s+provis|emenda|resolu[çc][ãa]o|portaria|instru[çc][ãa]o)"
                         r"\b[^.;\n]{0,40}$", re.I)
DEADLINE = re.compile(r"\bprazo\s+(?:legal\s+|m[áa]ximo\s+|improrrog[áa]vel\s+)?(?:de\s+)?(?P<n>\d{1,3})\s*"
                      r"(?:\([^)]{1,30}\)\s*)?(?P<unit>dias?\s+[úu]teis|dias?\s+corridos|dias?|horas|meses|anos)\b", re.I)
REQUEST = re.compile(r"^\s*(?:[a-z]\)|[ivx]{1,4}\)|\d{1,2}[.)]|[-•*])\s+(.{8,})", re.I)
MODES = {
    "resumo": ("Resumo da análise",
               "Resuma a análise do processo nas seções ### O caso (partes, peça, classe, tribunal e valor da causa), "
               "### O que se pede, ### Conferência das citações (o que o acervo confirmou e o que falhou) e "
               "### Datas e prazos."),
    "criticos": ("Pontos críticos",
                 "Liste os pontos críticos do processo, do mais grave para o menos grave, começando pelos alertas de "
                 "citação dos fatos verificados. Para cada um, diga o problema, por que importa e a fonte. Considere "
                 "também prazos, pedidos de maior impacto financeiro e lacunas de prova. Inclua só problemas que as "
                 "fontes ou os fatos verificados mostram; não suponha falhas que a peça não descreve."),
    "legais": ("Pontos legais",
               "Analise as normas e os precedentes das fontes LEX, agrupados por tema: o que cada dispositivo "
               "estabelece, se está vigente e como a peça o usa. Aponte dispositivos revogados ou não localizados e "
               "o dispositivo vigente correspondente quando ele estiver nas fontes LEX."),
    "acusacao": ("Pontos para a acusação",
                 "Liste os argumentos que favorecem o polo ativo ({ativo}): fatos alegados, dispositivos das fontes "
                 "LEX que sustentam a pretensão e fragilidades da peça do polo passivo. Para cada argumento, indique "
                 "a fonte e o apoio que ela dá (forte, moderado ou fraco)."),
    "defesa": ("Pontos para a defesa",
               "Liste os argumentos que favorecem o polo passivo ({passivo}): teses de defesa, dispositivos das "
               "fontes LEX que as sustentam e fragilidades das alegações do polo ativo. Para cada argumento, indique "
               "a fonte e o apoio que ela dá (forte, moderado ou fraco)."),
    "contratos": ("Impacto nos contratos",
                  "Explique como este processo se relaciona com os contratos da Nexora e com a revisão contratual em "
                  "andamento, usando as fontes do contrato e as verificações registradas."),
    "providencias": ("Próximos passos",
                     "Liste, numa lista numerada por prioridade, as providências para quem atua no processo: prazos "
                     "mencionados (sem calcular datas), citações a corrigir, provas e documentos a reunir e contratos "
                     "a revisar."),
    "favor_cliente": ("Argumentos a favor de {cliente}",
                      "Liste os argumentos que favorecem {cliente}: fatos alegados, dispositivos das fontes LEX que "
                      "sustentam a pretensão ou a defesa e fragilidades das alegações de {adversario}. Para cada "
                      "argumento, indique a fonte e o apoio que ela dá (forte, moderado ou fraco)."),
    "favor_adversario": ("Argumentos a favor de {adversario}",
                         "Liste os argumentos que favorecem {adversario}: fatos alegados, dispositivos das fontes LEX "
                         "que sustentam essa posição e fragilidades das alegações de {cliente}. Para cada argumento, "
                         "indique a fonte e o apoio que ela dá (forte, moderado ou fraco)."),
    "responder": ("Resposta às teses sem resposta",
                  "Liste as teses da parte contrária sem resposta (veja quadro_de_argumentos, status alegada) e, para "
                  "cada uma, os fatos, provas e dispositivos das fontes que permitem rebatê-la. Depois, escreva um "
                  "esqueleto de minuta com as seções DOS FATOS, DO DIREITO e DOS PEDIDOS, usando só as fontes. Marque "
                  "com [COMPLETAR] o que faltar."),
    "audiencia": ("Pauta de audiência",
                  "Liste os fatos controvertidos (veja os pontos controvertidos das decisões), as perguntas a fazer às "
                  "partes e às testemunhas e as provas a apresentar, com as fontes."),
}
# Limites da sala: trechos por peça, orçamento total de fontes e o resumo de uma peça.
SECTION_CHARS = 3000
DIGEST_CHARS = 24000
DIGEST_TASK = "Resuma esta peça em até 150 palavras: quem apresenta, o que alega, o que pede e quais dispositivos cita."
SCOPES = ("todas", "selecao", "desde_ultima_decisao")
MODE_WORDS = {"responder": 600, "audiencia": 400}
# Regras extras do prompt nas análises de processo: lei só pelo grafo (fontes LEX) ou pela própria peça.
GUIDANCE = ("Nesta análise de processo, mencione leis, artigos e precedentes somente a partir das fontes LEX, que vêm "
            "do grafo do acervo normativo, ou da própria peça. Não cite dispositivo de memória. Quando a peça citar "
            "um dispositivo sem fonte LEX, diga que ele não foi conferido no acervo. Fontes LEX com status "
            "'relacionado' não foram citadas na peça: deixe isso claro ao usá-las. Apresente argumentos possíveis, "
            "não um prognóstico do resultado. Organize a resposta com subtítulos ### e listas curtas, do mais "
            "importante para o menos importante.")
# Termos que buscam, nas normas citadas, artigos sobre o tema do modo que a peça não citou.
RELATED_TERMS = {
    "acusacao": "inadimplemento mora juros correcao monetaria cobranca credor pagamento perdas danos obrigacao "
                "descumprimento",
    "defesa": "contestacao reu defesa impugnacao onus prova provas reducao equitativa excessivo fato impeditivo "
              "extintivo modificativo",
    "providencias": "prazo prazos intimacao contestacao replica audiencia provas especificar",
}
AUTHOR = {"contestação": "Polo passivo", "réplica": "Polo ativo", "petição inicial": "Polo ativo"}
ORIGINS = {"citado":"citado na peça", "sucessor": "vigente, substitui norma revogada citada",
           "precedente": "precedente citado na peça", "regra": "fundamento de regra do contrato relacionado",
           "relacionado": "relacionado ao tema, não citado na peça"}


class UploadError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def court(segment, tr):
    n = int(tr)
    if segment == "8" and 1 <= n <= 27:
        return "TJDFT" if UFS[n - 1] == "DF" else f"TJ{UFS[n - 1]}"
    if segment == "4" and 1 <= n <= 6:
        return f"TRF{n}"
    if segment == "5":
        return "TST" if n == 0 else f"TRT{n}"
    if segment == "6" and 1 <= n <= 27:
        return f"TRE-{UFS[n - 1]}"
    return {"1": "STF", "2": "CNJ", "3": "STJ", "7": "STM"}.get(segment) or SEGMENTS.get(segment, "Não identificado")


def parse_cnj(text):
    """Números no padrão CNJ NNNNNNN-DD.AAAA.J.TR.OOOO, com o dígito verificador conferido (módulo 97)."""
    found = {}
    for m in CNJ.finditer(text):
        seq, dd, year, segment, tr, origin = m.groups()
        number = f"{seq}-{dd}.{year}.{segment}.{tr}.{origin}"
        if number in found or not 1900 < int(year) <= date.fromisoformat(today()).year + 1:
            continue
        expected = 98 - int(f"{seq}{year}{segment}{tr}{origin}00") % 97
        found[number] = {"number": number, "valid": int(dd) == expected, "expected_check": f"{expected:02d}",
                         "year": int(year), "segment": SEGMENTS.get(segment, "Não identificado"),
                         "court": court(segment, tr), "origin": origin,
                         "origin_label": "Originário do tribunal" if origin == "0000" else f"Unidade de origem {origin}"}
    numbers = list(found.values())
    return next((n for n in numbers if n["valid"]), numbers[0] if numbers else None), numbers


def money(text):
    return float(text.replace(".", "").replace(",", "."))


BOUNDARY = re.compile(r"[.;!?](?=\s+[A-ZÀ-Ý(\"“])|\n")


def sentence(text, start, end, limit=200):
    """Frase em torno da posição. Pontos em "art. 5" ou "R$ 160.000,00" não encerram a frase."""
    left = max((m.end() for m in BOUNDARY.finditer(text, max(0, start - 600), start)), default=max(0, start - 600))
    right = BOUNDARY.search(text, end)
    return clean(" ".join(text[left:right.start() + 1 if right else len(text)].split()), limit)


def timeline(text):
    events = {}
    for m in list(NUMERIC_DATE.finditer(text)) + list(LONG_DATE.finditer(text)):
        if NORM_BEFORE.search(text[max(0, m.start() - 60):m.start()]):
            continue
        day, month, year = m.groups()
        try:
            when = date(int(year), int(month) if month.isdigit() else MONTHS[normalize(month)], int(day))
        except (ValueError, KeyError):
            continue
        events.setdefault((when.isoformat(), sentence(text, m.start(), m.end())), None)
    return [{"date": d, "text": t} for d, t in sorted(events)][:20]


def split(text, pages=None):
    """Seções pela estrutura da peça (títulos em caixa alta ou Markdown); sem títulos, por página ou trecho."""
    lines = text.split("\n")
    heads = []
    for i, line in enumerate(lines):
        value = line.strip()
        heading = re.match(r"#{1,6}\s+(.+)", value)
        letters = [c for c in value if c.isalpha()]
        if heading:
            heads.append((i, heading[1].strip()))
        elif (len(letters) >= 4 and len(value) <= 90 and not value.endswith((",", ";"))
              and sum(c.isupper() for c in letters) / len(letters) > .85 and not CNJ.search(value)):
            heads.append((i, value.rstrip(":").strip()))
    sections = {}

    def put(title, body):
        if not body.strip():
            return
        key, n = title[:90], 2
        while key in sections:
            key, n = f"{title[:84]} ({n})", n + 1
        sections[key] = body.strip()

    if len(heads) >= 2:
        put("Cabeçalho", "\n".join(lines[:heads[0][0]]))
        for (index, title), following in zip(heads, heads[1:] + [(len(lines), "")]):
            put(title, "\n".join(lines[index:following[0]]))
    elif pages and len(pages) > 1:
        for n, page in enumerate(pages, 1):
            put(f"Página {n}", page)
    else:
        chunk, n = [], 1
        for paragraph in re.split(r"\n\s*\n", text):
            chunk.append(paragraph)
            if sum(map(len, chunk)) > 1800:
                put(f"Trecho {n}", "\n\n".join(chunk))
                chunk, n = [], n + 1
        put(f"Trecho {n}", "\n\n".join(chunk))
    return dict(list(sections.items())[:80]) or {"Texto": text.strip()}


def parties(text):
    found = []

    def add(name, role, side):
        name = re.sub(r"[*_`]+", "", CUT.split(name, 1)[0]).strip(" \t;:,–—-")
        if len(name) >= 3 and normalize(name) not in {normalize(p["name"]) for p in found}:
            found.append({"name": name[:120], "role": role, "side": side, "cnpj": None})

    for m in PARTY.finditer(text):
        role = m["role"].strip()
        side = "Polo ativo" if re.fullmatch(ACTIVE, role, re.I) else "Polo passivo"
        add(m["name"], role.capitalize(), side)
    if not found:
        if (m := QUALIFIED.search(text)):
            add(m["name"], "Parte", "Polo ativo")
        if (m := FACE.search(text)):
            add(m["name"], "Parte contrária", "Polo passivo")
    # A CNPJ belongs to the party named closest before it on the same line, as in a qualification paragraph.
    plain = normalize(text)
    for m in CNPJ.finditer(text):
        owner = max(((plain.rfind(normalize(p["name"]), max(0, m.start() - 300), m.start()), p) for p in found),
                    key=lambda item: item[0], default=(-1, None))
        if owner[0] >= 0 and "\n" not in plain[owner[0]:m.start()] and not owner[1]["cnpj"]:
            owner[1]["cnpj"] = m[0]
    return found


def requests(sections):
    items = []
    for key, value in sections.items():
        if re.search(r"pedido|requer", normalize(key)):
            items += [clean(m[1], 240) for line in value.split("\n") if (m := REQUEST.match(line))]
    return list(dict.fromkeys(items))[:12]


def extract(text, sections):
    main, numbers = parse_cnj(text)
    head = text[:3000]
    piece = min(((m.start(), name) for name, pattern in PIECES
                 if (m := re.search(pattern, head, re.I | re.M))), default=(0, None))[1]
    found = CLASS_LINE.search(text)
    classe = clean(found[1], 120) if found else None
    if not classe:
        plain = normalize(text)
        hits = [(plain.find(normalize(c)), c) for c in CLASSES if normalize(c) in plain]
        classe = min(hits)[1] if hits else None
    value = VALUE.search(text)
    deadlines = [{"amount": int(m["n"]), "unit": m["unit"].lower(), "text": sentence(text, m.start(), m.end())}
                 for m in DEADLINE.finditer(text)]
    return {"cnj": main, "numbers": numbers, "number": main["number"] if main else None, "piece": piece,
            "classe": classe, "parties": parties(text),
            "value": {"amount": money(value["v"]), "text": "R$ " + value["v"]} if value else None,
            "timeline": timeline(text), "deadlines": deadlines[:10], "requests": requests(sections)}


def datajud(data):
    """Converte a resposta da API pública do DataJud (CNJ) em texto com metadados e movimentos."""
    if isinstance(data, dict) and isinstance(data.get("hits"), dict):
        hits = data["hits"].get("hits") or []
        data = hits[0].get("_source", {}) if hits else {}
    if not isinstance(data, dict) or "numeroProcesso" not in data:
        return None

    def day(value):
        digits = re.sub(r"\D", "", str(value or ""))[:8]
        return f"{digits[6:8]}/{digits[4:6]}/{digits[:4]}" if len(digits) == 8 else ""

    def name(value):
        return value.get("nome", "") if isinstance(value, dict) else str(value or "")

    lines = [f"Processo nº {data['numeroProcesso']}", f"Classe: {name(data.get('classe'))}",
             f"Tribunal: {data.get('tribunal', '')}", f"Órgão julgador: {name(data.get('orgaoJulgador'))}",
             "Assuntos: " + ", ".join(name(a) for a in data.get("assuntos", []) or []),
             f"Data de ajuizamento: {day(data.get('dataAjuizamento'))}", "", "MOVIMENTOS"]
    for move in sorted(data.get("movimentos", []) or [], key=lambda m: str(m.get("dataHora", ""))):
        lines.append(f"- {day(move.get('dataHora'))} — {name(move)}")
    return "\n".join(lines)


PDF_TIMEOUT = 30
PDF_ERRORS = {
    "unavailable": (415, "Leitura de PDF indisponível: instale backend/requirements.txt (pypdf)."),
    "encrypted": (422, "O PDF está protegido por senha."),
    "invalid": (422, "Não foi possível ler o PDF."),
}


def pdf_pages(payload):
    """Texto de cada página. A leitura roda em processo filho (`pdf_worker.py`) com tempo limite."""
    try:
        done = subprocess.run([sys.executable, str(WORKER)], input=payload, capture_output=True,
                              timeout=PDF_TIMEOUT, cwd=str(ROOT))
    except subprocess.TimeoutExpired as exc:
        raise UploadError(422, "A leitura do PDF excedeu o tempo limite. Envie um arquivo menor.") from exc
    try:
        body = json.loads(done.stdout.decode("utf-8") or "{}")
    except ValueError:
        body = {}
    if done.returncode != 0 or "pages" not in body:
        status, message = PDF_ERRORS.get(body.get("error"), PDF_ERRORS["invalid"])
        raise UploadError(status, message)
    return body["pages"]


def decode_text(payload):
    """Texto de TXT, Markdown ou JSON. Aceita UTF-8 (com ou sem BOM), UTF-16 com BOM e cp1252. Recusa binário:
    antes, qualquer sequência de bytes virava texto com caracteres trocados e entrava na sala sem aviso."""
    if payload[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return payload.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise UploadError(422, "Não foi possível ler o texto deste arquivo. Salve em UTF-8.") from exc
    if b"\x00" in payload[:8192]:
        raise UploadError(422, "O arquivo parece binário, não texto. Envie TXT, Markdown ou JSON, ou um PDF com camada de texto.")
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return payload.decode("cp1252")
    except UnicodeDecodeError as exc:
        raise UploadError(422, "Codificação não reconhecida. Salve o arquivo em UTF-8.") from exc


def read(name, payload):
    """Texto da peça e, para PDF, o texto de cada página. Confere o formato antes de gastar a leitura."""
    ext = PureWindowsPath(name).suffix.lower()
    if ext not in FORMATS:
        raise UploadError(415, "Envie PDF, TXT, Markdown ou JSON.")
    if not payload:
        raise UploadError(422, "O arquivo está vazio.")
    if ext == ".pdf":
        if b"%PDF-" not in payload[:1024]:
            raise UploadError(422, "O arquivo não é um PDF válido.")
        pages = pdf_pages(payload)
        text = "\n\n".join(pages)
        if len(text.strip()) < 40:
            raise UploadError(422, "O PDF não tem camada de texto (provavelmente digitalizado). Envie uma versão pesquisável.")
        return text, pages
    text = decode_text(payload)
    if ext == ".json":
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise UploadError(422, "JSON inválido.") from exc
        converted = datajud(data)
        if converted is None and isinstance(data, dict):
            converted = next((data[k] for k in ("texto", "inteiro_teor", "conteudo", "content", "text")
                              if isinstance(data.get(k), str)), None)
        text = converted or json.dumps(data, ensure_ascii=False, indent=2)
    if not text.strip():
        raise UploadError(422, "O documento está vazio.")
    return text, None


PIECE_TYPES = ("petição inicial", "contestação", "réplica", "decisão interlocutória", "sentença", "acórdão",
               "recurso de apelação", "agravo de instrumento", "embargos de declaração", "laudo pericial",
               "ata de audiência", "prova documental", "movimentação processual", "outra")
SIDES = ("Polo ativo", "Polo passivo", "Juízo", "Perito", "Terceiro")
CLIENT_SIDES = ("Polo ativo", "Polo passivo")
JUDGE_PIECES = ("decisão interlocutória", "sentença", "acórdão")
# Arestas de sala: recriadas a cada `refresh` a partir dos agregados.
ROOM_EDGES = ("CASE_CITES_NORM", "CASE_CITES_PRECEDENT", "CASE_INVOLVES_PARTY", "CASE_RELATES_TO_CONTRACT")
LEVEL_ORDER = {"alta": 0, "média": 1, "info": 2}


def meta(doc):
    return doc.get("metadata") or {}


def default_side(piece):
    """Polo ou órgão que apresenta a peça, pelo tipo. Sem autor definido, fica sem polo."""
    if piece in AUTHOR:
        return AUTHOR[piece]
    if piece in JUDGE_PIECES:
        return "Juízo"
    if piece == "laudo pericial":
        return "Perito"
    return None


def cnj_or_422(number):
    main, _ = parse_cnj(number)
    if not main:
        raise UploadError(422, "Número CNJ inválido: use o formato NNNNNNN-DD.AAAA.J.TR.OOOO.")
    if not main["valid"]:
        raise UploadError(422, f"Número CNJ inválido: dígito verificador esperado {main['expected_check']}.")
    return main


def check_piece(piece, side, filed):
    """Tipo, polo e data de protocolo da peça. Valor fora da lista, ou data futura, é recusado com 422."""
    if piece is not None and piece not in PIECE_TYPES:
        raise UploadError(422, f"Tipo de peça desconhecido: {piece}.")
    if side is not None and side not in SIDES:
        raise UploadError(422, f"Polo desconhecido: {side}.")
    if filed is not None:
        try:
            when = date.fromisoformat(filed)
        except ValueError as exc:
            raise UploadError(422, "Data de protocolo inválida: use AAAA-MM-DD.") from exc
        if when > date.fromisoformat(today()):
            raise UploadError(422, "A data de protocolo não pode ser posterior à data de hoje.")
    return piece, side, filed


def client_or_422(side):
    if side is not None and side not in CLIENT_SIDES:
        raise UploadError(422, f"Lado do cliente desconhecido: {side}.")
    return side


def can_see(record, actor):
    """Sala visível ao ator: quem está na equipe, ou perfil com `process:all`."""
    return actor in record.get("members", []) or "process:all" in permissions.permissions(actor)


def hidden_nodes(s, actor):
    """Ids do grafo que o ator não pode ver: salas fora da equipe, com as peças e os argumentos delas. Partes e
    fornecedores continuam visíveis, porque são entidades compartilhadas com os contratos."""
    hidden = set()
    rooms = set()
    for record in s.all("processes"):
        if not can_see(record, actor):
            rooms.add(record["id"])
            hidden.add(record["id"])
            hidden.update(record.get("documents") or [])
    hidden.update(a["id"] for a in s.all("arguments") if a.get("process") in rooms)
    return hidden


def find_by_number(s, number):
    """Compara só os dígitos: "1023456-79.2025.8.26.0100" e "10234567920258260100" são o mesmo processo."""
    digits = re.sub(r"\D", "", number or "")
    if not digits:
        return None
    return next((p for p in s.all("processes") if p.get("number") and re.sub(r"\D", "", p["number"]) == digits), None)


def ordered(s, record):
    """Peças dos autos na ordem do processo: data de protocolo (sem data, no fim) e, empatadas, a anexação."""
    documents = [d for d in (s.get("documents", i) for i in record.get("documents", [])) if d]
    return sorted(documents, key=lambda d: (meta(d).get("filed") or "9999-12-31", record["documents"].index(d["id"])))


def digest_of(text):
    text = text.replace("\r\n", "\n").replace("\x00", "")[:MAX_CHARS]
    return text, hashlib.sha256(text.encode()).hexdigest()[:10]


def guard_duplicate(s, doc_id, process_id):
    existing = s.get("documents", doc_id)
    if not existing:
        return
    owner = meta(existing).get("process")
    if owner == process_id:
        raise UploadError(409, "Esta peça já está nos autos.")
    raise UploadError(409, f"Esta peça já está na sala {owner}.")


def section_with(sections, needle):
    """Seção em que o texto aparece; sem achar, a primeira."""
    target = normalize(needle)
    return next((k for k, v in sections.items() if target in normalize(v)), next(iter(sections), None))


def locate(s, doc_id, needle):
    document = s.get("documents", doc_id)
    return section_with(document["sections"], needle) if document else None


def match_entities(parties, entities):
    """Liga a parte a fornecedor ou órgão do grafo quando o nome aparece no texto."""
    for party in parties:
        plain = normalize(party["name"])
        for node in entities:
            label = normalize(node["label"])
            key = label.split()[0] if node["type"] == "Organization" else label
            if len(key) >= 4 and re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", plain):
                party.update(entity=node["id"], entity_type=node["type"])
                break
    return parties


def save(s, id, **changes):
    current = s.get("processes", id)
    return s.put("processes", id, **{**{k: v for k, v in current.items() if k != "id"}, **changes})


# ---------------------------------------------------------------- ficha do processo (fase U1)

AREAS = ("cível", "consumidor", "empresarial", "trabalhista", "tributário", "administrativo", "penal", "outra")
PHASES = ("pré-processual", "postulatória", "saneamento", "instrutória", "decisória", "recursal",
          "cumprimento de sentença", "execução", "encerrado")
RISKS = ("provável", "possível", "remota")
PROFILE_SOURCES = ("informado", "datajud")
PARTY_SIDES = ("Polo ativo", "Polo passivo")
MAX_PARTIES = 20
MAX_CONTRACTS = 10
MAX_SUBJECTS = 10
PARTY_ID = re.compile(r"^PTY-[0-9a-f]{8}$")
# Fase sugerida pelo tipo da última peça com data (só aparece na tela; nunca é aplicada sozinha).
PHASE_HINTS = {"petição inicial": "postulatória", "contestação": "postulatória", "réplica": "postulatória",
               "laudo pericial": "instrutória", "ata de audiência": "instrutória", "sentença": "decisória",
               "recurso de apelação": "recursal", "agravo de instrumento": "recursal",
               "embargos de declaração": "recursal", "acórdão": "recursal"}
EMPTY_PROFILE = {"area": None, "phase": None, "court_unit": None, "classe": None, "subjects": [], "filed": None,
                 "value": None, "objective": None, "objective_ai": True, "risk": None, "provision": None,
                 "contracts": [], "owner": None, "no_deadline": False, "sources": {}}


def auto_title(number, declared=()):
    """Título automático: clientes × contrários, com as partes declaradas; sem elas, o número do processo."""
    clients = [p["name"] for p in declared if p.get("client")]
    adverse = [p["name"] for p in declared if not p.get("client")]
    if clients and adverse:
        return f"{' e '.join(clients)} × {' e '.join(adverse)}"
    if clients or adverse:
        return " e ".join(clients or adverse)
    return f"Processo {number}" if number else "Processo sem número CNJ"


def node_label(pid, number):
    """Rótulo do nó no grafo. Nunca o título livre: ele pode trazer nomes de pessoas físicas."""
    return f"Processo {number}" if number else f"Sala {pid[-6:]}"


def valid_cpf(digits):
    """Dígitos verificadores do CPF (módulo 11)."""
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(digits[i]) * (size + 1 - i) for i in range(size))
        if int(digits[size]) != (total * 10 % 11) % 10:
            return False
    return True


def valid_cnpj(digits):
    """Dígitos verificadores do CNPJ (módulo 11, pesos da Receita Federal)."""
    if len(digits) != 14 or len(set(digits)) == 1:
        return False

    def check(base, weights):
        rest = sum(int(d) * w for d, w in zip(base, weights)) % 11
        return "0" if rest < 2 else str(11 - rest)

    return (check(digits[:12], (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)) == digits[12]
            and check(digits[:13], (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)) == digits[13])


def doc_or_422(value):
    """CPF (11 dígitos) ou CNPJ (14) da parte, só dígitos, com o verificador conferido. Outro tamanho é recusado."""
    if value is None or not str(value).strip():
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) == 11:
        if not valid_cpf(digits):
            raise UploadError(422, "CPF com dígito verificador inválido.")
    elif len(digits) == 14:
        if not valid_cnpj(digits):
            raise UploadError(422, "CNPJ com dígito verificador inválido.")
    else:
        raise UploadError(422, "Documento da parte: informe um CPF (11 dígitos) ou um CNPJ (14 dígitos).")
    return digits


def cnpj_mask(digits):
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


def brl(amount):
    """Valor em reais no formato pt-BR: R$ 1.250.000,00."""
    text = f"{amount:,.2f}".replace(",", "§").replace(".", ",").replace("§", ".")
    return f"R$ {text}"


def br_date(iso):
    """Data AAAA-MM-DD em dd/mm/aaaa; sem data, 'sem data'."""
    return date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else "sem data"


def text_or_422(value, label, limit):
    """Texto livre sem espaços extras; vazio vira None; acima do limite é recusado."""
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    if not text:
        return None
    if len(text) > limit:
        raise UploadError(422, f"{label}: no máximo {limit} caracteres.")
    return text


def party_rows(items, client_side=None):
    """Partes declaradas, validadas: nome, polo, documento, papel, advogado e a marca de cliente. Mantém o ID enviado
    quando ele tem o formato PTY-<8 hexadecimais>; senão, cria um. Partes do cliente precisam estar num só polo, e
    esse polo é o `client_side`, quando ele já está definido."""
    if len(items) > MAX_PARTIES:
        raise UploadError(422, f"Use no máximo {MAX_PARTIES} partes.")
    rows, used = [], set()
    for item in items:
        name = text_or_422(item.get("name"), "Nome da parte", 160) or ""
        if len(name) < 3:
            raise UploadError(422, "Nome da parte: informe ao menos 3 caracteres.")
        side = item.get("side")
        if side not in PARTY_SIDES:
            raise UploadError(422, "Polo da parte: use Polo ativo ou Polo passivo.")
        pid = item.get("id")
        if not (pid and PARTY_ID.match(pid)) or pid in used:
            pid = "PTY-" + uuid4().hex[:8]
        used.add(pid)
        rows.append({"id": pid, "name": name, "side": side,
                     "role": text_or_422(item.get("role"), "Papel da parte", 40),
                     "doc": doc_or_422(item.get("doc")), "client": bool(item.get("client")),
                     "counsel": text_or_422(item.get("counsel"), "Advogado", 160)})
    clients = {r["side"] for r in rows if r["client"]}
    if len(clients) > 1:
        raise UploadError(422, "As partes do cliente precisam estar no mesmo polo.")
    if clients and client_side and client_side not in clients:
        raise UploadError(422, "A parte cliente precisa estar no polo do cliente.")
    return rows


def validate_profile(s, record, p):
    """Regras da ficha, depois da mescla: listas, datas, valores, contratos existentes e responsável da equipe."""
    if p["area"] is not None and p["area"] not in AREAS:
        raise UploadError(422, "Área do direito desconhecida.")
    if p["phase"] is not None and p["phase"] not in PHASES:
        raise UploadError(422, "Fase processual desconhecida.")
    if p["risk"] is not None and p["risk"] not in RISKS:
        raise UploadError(422, "Classificação de risco: use provável, possível ou remota.")
    p["court_unit"] = text_or_422(p["court_unit"], "Vara ou órgão julgador", 160)
    p["classe"] = text_or_422(p["classe"], "Classe", 120)
    p["objective"] = text_or_422(p["objective"], "Objetivo do cliente", 1000)
    p["owner"] = text_or_422(p["owner"], "Responsável", 60)
    p["subjects"] = [item for item in (text_or_422(a, "Assunto", 120) for a in (p["subjects"] or [])) if item]
    if len(p["subjects"]) > MAX_SUBJECTS:
        raise UploadError(422, f"Use no máximo {MAX_SUBJECTS} assuntos.")
    if p["filed"] is not None:
        try:
            when = date.fromisoformat(p["filed"])
        except ValueError as exc:
            raise UploadError(422, "Data de distribuição inválida: use AAAA-MM-DD.") from exc
        if when > date.fromisoformat(today()):
            raise UploadError(422, "A data de distribuição não pode ser posterior à data de hoje.")
    for key in ("value", "provision"):
        if p[key] is not None:
            p[key] = float(p[key])
            if p[key] < 0:
                raise UploadError(422, "Valores da ficha não podem ser negativos.")
    if p["provision"] is not None and p["risk"] is None:
        raise UploadError(422, "Valor provisionado exige a classificação de risco.")
    contracts = list(dict.fromkeys(p["contracts"] or []))
    if len(contracts) > MAX_CONTRACTS:
        raise UploadError(422, f"Use no máximo {MAX_CONTRACTS} contratos.")
    for cid in contracts:
        if not s.get("contracts", cid):
            raise UploadError(422, f"Contrato não encontrado: {cid}.")
    p["contracts"] = contracts
    if p["owner"] is not None and p["owner"] not in (record.get("members") or []):
        raise UploadError(422, "O responsável precisa ser da equipe da sala.")
    p["objective_ai"] = bool(p["objective_ai"])
    p["no_deadline"] = bool(p["no_deadline"])


def profile_merge(s, record, changes):
    """Mescla `changes` na ficha e valida a ficha inteira. Campo enviado como None é limpo. Origem `datajud` não troca
    campo que a equipe já informou. Devolve a ficha nova, com todos os campos."""
    current = {**EMPTY_PROFILE, **(record.get("profile") or {})}
    merged = {**current, "contracts": list(current["contracts"]), "subjects": list(current["subjects"])}
    sources = dict(current.get("sources") or {})
    incoming = dict(changes)
    origins = incoming.pop("sources", None) or {}
    for key, value in incoming.items():
        if key not in EMPTY_PROFILE or key == "sources":
            raise UploadError(422, f"Campo de ficha desconhecido: {key}.")
        origin = origins.get(key, "informado")
        if origin not in PROFILE_SOURCES:
            raise UploadError(422, "Origem da ficha: use informado ou datajud.")
        if origin == "datajud" and sources.get(key) == "informado" and current.get(key) not in (None, [], ""):
            continue  # dado automático não sobrescreve o que a equipe informou
        merged[key] = value
        if key in ("objective_ai", "no_deadline"):
            continue
        if value in (None, [], ""):
            sources.pop(key, None)
        else:
            sources[key] = origin
    merged["sources"] = sources
    validate_profile(s, record, merged)
    return merged


def set_parties(s, record, items, actor="mariana"):
    """Substitui as partes declaradas, valida as marcas de cliente e recalcula a sala."""
    rows = party_rows(items, (record.get("client") or {}).get("side"))
    client = dict(record.get("client") or {"side": None, "party": None})
    clients = [r["side"] for r in rows if r["client"]]
    if clients and not client.get("side"):
        client["side"] = clients[0]
    save(s, record["id"], declared_parties=rows, client=client)
    s.audit("Partes da sala alteradas", record["id"], actor, ", ".join(r["name"] for r in rows) or "nenhuma")
    return refresh(s, record["id"])


def mask_names(record):
    """Nomes que a IA não pode receber: pessoas físicas das partes e os advogados, sem o número da OAB."""
    names = governance.personal_names(record.get("parties"))
    for party in record.get("parties") or []:
        counsel = re.split(r"\bOAB\b|[/,(]|\d", party.get("counsel") or "", maxsplit=1)[0].strip()
        if len(counsel) >= 3:
            names.append(counsel)
    return names


def ai_parties(record):
    """Partes como a IA vê: nome, polo, papel e CNPJ. CPF, documento e advogado não saem do servidor."""
    return [{"name": p["name"], "side": p["side"], "role": p.get("role"), "cnpj": p.get("cnpj")}
            for p in record.get("parties") or []]


def declared_entry(item):
    """Parte declarada no agregado da sala: aparece mesmo sem peça, com a origem `informado`."""
    doc = item.get("doc")
    return {"id": item["id"], "name": item["name"], "side": item["side"], "role": item.get("role"),
            "client": bool(item.get("client")), "counsel": item.get("counsel"),
            "cpf": doc if doc and len(doc) == 11 else None,
            "cnpj": cnpj_mask(doc) if doc and len(doc) == 14 else None,
            "documents": [], "sources": ["informado"]}


def declared_match(party, declared):
    """Parte declarada que é a mesma parte da peça: mesmo nome normalizado ou mesmo CNPJ."""
    key = normalize(party["name"])
    cnpj = re.sub(r"\D", "", party.get("cnpj") or "")
    for item in declared:
        if normalize(item["name"]) == key or (len(cnpj) == 14 and item.get("doc") == cnpj):
            return item
    return None


def value_of(profile, pieces):
    """Valor da causa: o informado prevalece; sem ele, o da peça mais recente que o tiver, com o ID da peça."""
    if profile.get("value") is not None:
        origin = (profile.get("sources") or {}).get("value", "informado")
        return {"amount": profile["value"], "text": brl(profile["value"]), "source": origin}
    found = next(((doc_id, ext["value"]) for doc_id, _, ext in reversed(pieces) if ext.get("value")), None)
    return {**found[1], "source": found[0]} if found else None


def phase_hint(s, record, profile):
    """Fase sugerida pela última peça com data. Decisão interlocutória só sugere saneamento com a palavra no texto."""
    dated = [d for d in ordered(s, record) if meta(d).get("filed")]
    if not dated:
        return None
    last = dated[-1]
    piece = meta(last).get("piece")
    if piece == "decisão interlocutória":
        text = normalize(last.get("content") or "")
        phase = "saneamento" if "saneador" in text or "saneamento" in text else None
    else:
        phase = PHASE_HINTS.get(piece)
    if not phase or phase == profile.get("phase"):
        return None
    return {"phase": phase, "reason": f"Última peça: {piece} · {br_date(meta(last)['filed'])}"}


def situation(s, record):
    """Situação da sala para a faixa do topo. Calculada sem IA, só com o que está gravado."""
    from . import arguments as argslib  # local: arguments importa este módulo
    profile = {**EMPTY_PROFILE, **(record.get("profile") or {})}
    reference = date.fromisoformat(today())
    open_tasks = [t for t in tasklib.tasks_of(s, record) if t.get("status") == "aberta" and t.get("due")]
    nxt = open_tasks[0] if open_tasks else None
    past = [e for e in record.get("timeline", []) if e["date"] <= today()]
    last = past[-1] if past else None
    board = argslib.board(s, record)
    theses = None
    if board["client"]:
        columns = board["columns"]
        theses = {key: len(columns[key]) for key in ("favor", "contra", "sem_resposta", "em_disputa")}
    proposed = sum(1 for t in s.all("case_tasks") if t.get("process") == record["id"] and t.get("status") == "proposta")
    return {
        "phase": profile.get("phase"),
        "phase_hint": phase_hint(s, record, profile),
        "next_task": {"id": nxt["id"], "title": nxt["title"], "due": nxt["due"], "overdue": nxt["overdue"],
                      "soon": nxt["soon"], "business_days": prazos.business_days_between(
                          reference, date.fromisoformat(nxt["due"]), record.get("court"))} if nxt else None,
        "last_event": {"date": last["date"], "text": last["text"], "source": last["source"],
                       "document": last.get("document")} if last else None,
        "theses": theses,
        "proposals": {"tasks": proposed, "arguments": len(board["proposals"])},
    }


def readiness(s, record, situated):
    """Checklist da sala, nesta ordem. Feito quando o dado existe; sem IA."""
    profile = {**EMPTY_PROFILE, **(record.get("profile") or {})}
    cnj = record.get("cnj")
    side = (record.get("client") or {}).get("side")
    parties = record.get("parties") or []
    docs = ordered(s, record)
    items = [
        ("number", "Número CNJ válido", bool(cnj and cnj.get("valid")) or profile.get("phase") == "pré-processual"),
        ("client", "Cliente definido", bool(side) and any(p.get("client") for p in parties)),
        ("adverse", "Parte contrária identificada", bool(side) and any(p["side"] != side for p in parties)),
        ("pieces", "Peças nos autos", bool(docs)),
        ("reviewed", "Peças conferidas", bool(docs) and all(meta(d).get("reviewed") for d in docs)),
        ("phase", "Fase atual definida", bool(profile.get("phase"))),
        ("objective", "Objetivo do cliente registrado", bool(profile.get("objective"))),
        ("deadline", "Prazo em curso cadastrado", situated["next_task"] is not None or bool(profile.get("no_deadline"))),
        ("owner", "Responsável definido", bool(profile.get("owner"))),
    ]
    return {"done": sum(done for _, _, done in items), "total": len(items),
            "items": [{"key": key, "label": label, "done": done} for key, label, done in items]}


# Foco por fase: abas na ordem em que importam, pendências que saem do Painel e a frase de orientação. Nada é apagado:
# a interface guarda a opção "Mostrar tudo". Prazo vencido nunca sai, em nenhuma fase.
ALL_TABS = ("painel", "andamento", "teses", "analises", "prazos", "fundamentos", "relacoes")
PHASE_FOCUS = {
    "pré-processual": (("painel", "teses", "prazos", "relacoes", "analises", "fundamentos", "andamento"),
                       ("tese_sem_resposta", "consistencia_desatualizada"),
                       "Antes da distribuição: a ficha, as teses e o prazo de protocolo vêm primeiro."),
    "postulatória": (("painel", "prazos", "teses", "analises", "fundamentos", "andamento", "relacoes"),
                     ("consistencia_desatualizada",),
                     "Resposta e réplica: confira o prazo, as teses sem resposta e as normas citadas."),
    "saneamento": (("painel", "prazos", "teses", "fundamentos", "analises", "andamento", "relacoes"),
                   ("consistencia_desatualizada",),
                   "Saneamento: pontos controvertidos, provas e prazos de manifestação."),
    "instrutória": (("painel", "prazos", "teses", "analises", "andamento", "fundamentos", "relacoes"),
                    ("consistencia_desatualizada",),
                    "Instrução: prova, perícia e audiência. O simulador de audiência fica na aba Teses."),
    "decisória": (("painel", "analises", "teses", "fundamentos", "prazos", "andamento", "relacoes"),
                  ("propostas",),
                  "Aguardando decisão: revise a decisão, os fundamentos e as teses que ela deve tratar."),
    "recursal": (("painel", "prazos", "teses", "fundamentos", "analises", "andamento", "relacoes"),
                 ("tese_sem_resposta", "consistencia_desatualizada"),
                 "Recurso: prazo recursal, teses da decisão e fundamentos. Confira o cabimento antes."),
    "cumprimento de sentença": (("painel", "prazos", "andamento", "relacoes", "fundamentos", "analises", "teses"),
                                ("tese_sem_resposta", "consistencia_desatualizada"),
                                "Cumprimento: prazos, bens e andamento. As teses de mérito já estão decididas."),
    "execução": (("painel", "prazos", "andamento", "relacoes", "fundamentos", "analises", "teses"),
                 ("tese_sem_resposta", "consistencia_desatualizada"),
                 "Execução: penhora, prazos e andamento. Teses de mérito já não mudam o resultado."),
    "encerrado": (("andamento", "fundamentos", "painel", "relacoes", "prazos", "teses", "analises"),
                  ("tese_sem_resposta", "consistencia_desatualizada", "propostas", "ficha_incompleta"),
                  "Encerrado: consulta e histórico. Use a aba Andamento para o que foi decidido."),
}
NO_PHASE_FOCUS = (ALL_TABS, (), "Defina a fase atual na ficha para o Painel mostrar só o que importa agora.")


def focus(record):
    """Foco da sala para a fase atual: ordem das abas, códigos de pendência que saem do Painel e a orientação."""
    phase = {**EMPTY_PROFILE, **(record.get("profile") or {})}.get("phase")
    tabs, hide, headline = PHASE_FOCUS.get(phase, NO_PHASE_FOCUS)
    return {"phase": phase, "headline": headline, "tabs": list(tabs), "hide": list(hide)}


def pendencias(s, record):
    """Pendências da sala, sem IA, do mais grave ao menos grave. Só entram itens com contagem > 0. `tab` é a aba da
    sala que resolve o item (a mesma chave de RoomTab em index.tsx) e `ids` lista os registros envolvidos."""
    from . import arguments as argslib  # local: arguments importa este módulo
    tasks = tasklib.tasks_of(s, record)
    board = argslib.board(s, record)
    columns = board["columns"] or {}
    overdue = [t["id"] for t in tasks if t.get("status") == "aberta" and t.get("overdue")]
    unreviewed = [d["id"] for d in ordered(s, record) if not meta(d).get("reviewed")]
    unanswered = [c["argument"]["id"] for c in columns.get("sem_resposta", [])]
    proposed_tasks = [t["id"] for t in tasks if t.get("status") == "proposta"]
    proposed = proposed_tasks + [t["id"] for t in board["proposals"]]
    unfinished = [item["key"] for item in readiness(s, record, situation(s, record))["items"] if not item["done"]]

    def item(code, label, tab, ids, count=None):
        return {"code": code, "label": label, "count": len(ids) if count is None else count, "tab": tab, "ids": ids}

    found = [
        item("prazo_vencido", "Prazos vencidos", "prazos", overdue),
        item("peca_nao_conferida", "Peças não conferidas", "painel", unreviewed),
        item("tese_sem_resposta", "Teses sem resposta", "teses", unanswered),
        item("propostas", "Propostas a confirmar", "prazos" if proposed_tasks else "teses", proposed),
        item("consistencia_desatualizada", "Consistência desatualizada", "analises", [],
             count=int(bool(record.get("consistency_outdated")))),
        item("ficha_incompleta", "Ficha incompleta", "painel", unfinished),
    ]
    return [p for p in found if p["count"] > 0]


def create(s, actor, number=None, title=None, client_side=None, client_party=None, secret=False, synthetic=False,
           parties=None, profile=None, members=None):
    """Cria a sala. Com número CNJ, o ID é PROC-<20 dígitos do CNJ>; sem número, PROC-<12 hexadecimais>. Partes e ficha
    entram validadas. Sem `parties`, `client_party` vira a parte cliente, no polo `client_side` (ou Polo ativo)."""
    cnj = cnj_or_422(number) if number else None
    if cnj and (found := find_by_number(s, cnj["number"])):
        raise UploadError(409, f"Já existe uma sala para este processo: {found['id']}")
    pid = "PROC-" + re.sub(r"\D", "", cnj["number"]) if cnj else "PROC-" + uuid4().hex[:12]
    side = client_or_422(client_side or None)
    if parties is None and (client_party or "").strip():
        parties = [{"name": client_party.strip(), "side": side or "Polo ativo", "client": True}]
        side = side or "Polo ativo"
    rows = party_rows(parties or [], side)
    if side is None and any(r["client"] for r in rows):
        side = next(r["side"] for r in rows if r["client"])
    title = (title or "").strip()[:160] or None
    number_value = cnj["number"] if cnj else None
    s.node(pid, "LegalCase", node_label(pid, number_value), number=number_value)
    record = s.put("processes", pid, number=number_value, number_manual=bool(cnj), cnj=cnj,
                   numbers=[cnj] if cnj else [], court=cnj["court"] if cnj else None, classe=None,
                   value=None, title=title or auto_title(number_value, rows), title_auto=title is None,
                   client={"side": side, "party": None}, secret=bool(secret),
                   members=list(dict.fromkeys([actor, *(members or [])])), documents=[], parties=[],
                   declared_parties=rows, profile=dict(EMPTY_PROFILE), norms=[], precedents=[], unresolved=[],
                   alerts=[], timeline=[], deadlines=[], requests=[], suppliers=[], contracts=[], contract_links=[],
                   consistency_outdated=False, date=today(), updated=today(), actor=actor,
                   synthetic=bool(synthetic), corpus=bool(s.corpus))
    record = save(s, pid, profile=profile_merge(s, record, profile or {}))
    record = refresh(s, pid)
    s.audit("Sala criada", pid, actor, record["title"])
    return record


def add_document(s, process_id, name, text, fmt, size, pages=None, actor="mariana", piece=None, side=None,
                 filed=None, synthetic=False):
    """Lê a peça, confere citações e partes, grava o documento e recalcula a sala. Devolve (sala, peça)."""
    piece, side, filed = check_piece(piece, side, filed)
    text, digest = digest_of(text)
    doc_id = f"DOC-PROC-{digest}"
    guard_duplicate(s, doc_id, process_id)
    room = s.get("processes", process_id)
    sections = split(text, pages)
    info = extract(text, sections)
    checked = verify(s.corpus, sections)
    kind = piece or info["piece"] or "outra"
    # Conferida: tipo, polo e data foram informados por uma pessoa, não detectados.
    reviewed = piece is not None and side is not None and filed is not None
    side = side if side is not None else default_side(kind)
    first = next(iter(sections))
    parties = match_entities(info["parties"], [n for n in s.all("entities") if n["type"] in ("Supplier", "Organization")])
    alerts = list(checked["alerts"])
    main = info["cnj"]
    if main and not main["valid"]:
        alerts.insert(0, {"level": "alta", "kind": "cnj_invalido", "section": section_with(sections, main["number"][:7]),
                          "title": f"Número {main['number']}: dígito verificador inválido",
                          "detail": f"Pelo módulo 97 da Resolução CNJ 65/2008, o dígito esperado é "
                                    f"{main['expected_check']}. Confira o número antes de peticionar."})
    if main and main["valid"] and room.get("number") and \
            re.sub(r"\D", "", main["number"]) != re.sub(r"\D", "", room["number"]):
        alerts.insert(0, {"level": "alta", "kind": "cnj_divergente", "section": section_with(sections, main["number"]),
                          "title": "Peça com número de processo diferente da sala",
                          "detail": f"A peça traz o número {main['number']}; a sala é {room['number']}."})
    extraction = {"number": info["number"], "cnj": main, "numbers": info["numbers"], "piece": kind,
                  "classe": info["classe"], "parties": parties, "value": info["value"], "timeline": info["timeline"],
                  "deadlines": info["deadlines"], "requests": info["requests"], "norms": checked["norms"],
                  "precedents": checked["precedents"], "unresolved": checked["unresolved"], "alerts": alerts,
                  "contracts_cited": sorted(set(re.findall(r"\bCTR-\d{4}-\d{3}\b", text)))}
    title = " · ".join(x for x in (kind.capitalize(), info["number"] or name) if x)
    s.ingest(doc_id, sections, content=text, method="extração", title=title[:255], source="upload",
             type="Processo judicial", author=next((p["name"] for p in parties), "Não identificado"),
             date=today(), start=None, end=None, status="anexado", version=1, authority=1,
             metadata={"format": fmt, "bytes": size, "file": name, "process": process_id, "classification": "processo",
                       "piece": kind, "side": side, "filed": filed, "reviewed": reviewed,
                       "pages": len(pages) if pages else None,
                       "chars": len(text), "extraction": extraction, **({"synthetic": True} if synthetic else {})})
    s.edge(process_id, doc_id, "CASE_HAS_DOCUMENT", doc_id, first, method="extração")
    save(s, process_id, documents=list(dict.fromkeys([*room.get("documents", []), doc_id])))
    record = refresh(s, process_id)
    s.audit("Peça anexada", doc_id, actor, f"{kind} · {len(alerts)} alertas")
    return record, s.get("documents", doc_id)


def attach(s, name, text, fmt, size, pages=None, actor="mariana", synthetic=False, piece=None, side=None, filed=None):
    """Anexa a peça à sala do mesmo número CNJ ou cria a sala. Devolve (sala, peça, matched)."""
    text, digest = digest_of(text)
    main = parse_cnj(text)[0]
    valid = main if main and main["valid"] else None
    room = find_by_number(s, valid["number"]) if valid else None
    guard_duplicate(s, f"DOC-PROC-{digest}", room["id"] if room else None)
    if room and not can_see(room, actor):
        raise UploadError(409, "Já existe uma sala para este processo. Peça à equipe o acesso.")
    matched = room is not None
    if room is None:
        room = create(s, actor, number=valid["number"] if valid else None, synthetic=synthetic)
    record, doc = add_document(s, room["id"], name, text, fmt, size, pages, actor, piece, side, filed, synthetic)
    return record, doc, matched


def refresh(s, process_id, changed=True):
    """Recalcula os agregados da sala a partir de `metadata.extraction` de cada peça e da ficha, e refaz as arestas
    de sala. Partes declaradas entram primeiro e nunca têm nome, polo ou papel trocados por dado extraído; o que a
    peça traz só acrescenta a origem. `changed=False` só na migração e na edição da ficha, para não marcar a
    consistência como desatualizada."""
    record = s.get("processes", process_id)
    docs = ordered(s, record)
    pieces = [(d["id"], meta(d), meta(d).get("extraction") or {}) for d in docs]
    number, cnj, numbers, court = record.get("number"), record.get("cnj"), record.get("numbers") or [], record.get("court")
    if not record.get("number_manual"):
        found = next((ext for _, _, ext in pieces if ext.get("cnj") and ext["cnj"]["valid"]), None)
        number, cnj, numbers = (found["cnj"]["number"], found["cnj"], found["numbers"]) if found else (None, None, [])
        court = cnj["court"] if cnj else None
    declared = record.get("declared_parties") or []
    profile = {**EMPTY_PROFILE, **(record.get("profile") or {})}
    classe = profile.get("classe") or next((ext["classe"] for _, _, ext in pieces if ext.get("classe")), None)
    value = value_of(profile, pieces)
    title = auto_title(number, declared) if record.get("title_auto") else record.get("title")

    # Partes: as declaradas primeiro (origem "informado"), depois as extraídas que não casam com nenhuma.
    alerts = {}
    merged = {("decl", item["id"]): declared_entry(item) for item in declared}
    match_entities(list(merged.values()), [n for n in s.all("entities") if n["type"] in ("Supplier", "Organization")])
    for doc_id, doc_meta, ext in pieces:
        for party in ext.get("parties", []):
            item = declared_match(party, declared)
            if item:
                entry = merged[("decl", item["id"])]
                if doc_id not in entry["documents"]:
                    entry["documents"].append(doc_id)
                    entry["sources"].append(doc_id)
                for field in ("cnpj", "entity", "entity_type"):
                    if not entry.get(field) and party.get(field):
                        entry[field] = party[field]
                if party["side"] != item["side"]:
                    title_text = (f"{item['name']} aparece no {party['side']} na peça "
                                  f"{doc_meta.get('piece') or 'outra'} · {br_date(doc_meta.get('filed'))}")
                    alert = alerts.setdefault(("polo_divergente", title_text), {
                        "level": "média", "kind": "polo_divergente", "title": title_text,
                        "detail": f"Na ficha, a parte está no {item['side']}. Confira a ficha ou a peça.",
                        "documents": []})
                    if doc_id not in alert["documents"]:
                        alert["documents"].append(doc_id)
                continue
            entry = merged.setdefault(("ext", normalize(party["name"])), {**party, "documents": [], "sources": []})
            if doc_id not in entry["documents"]:
                entry["documents"].append(doc_id)
                entry["sources"].append(doc_id)
            for field in ("cnpj", "entity", "entity_type"):
                if not entry.get(field) and party.get(field):
                    entry[field] = party[field]
    parties = list(merged.values())
    norms = merge_items(pieces, "norms", lambda item: item["id"])
    precedents = merge_items(pieces, "precedents", lambda item: item.get("id") or "texto:" + normalize(item["text"]))
    unresolved = [{**item, "document": doc_id} for doc_id, _, ext in pieces for item in ext.get("unresolved", [])]
    deadlines = [{**item, "document": doc_id} for doc_id, _, ext in pieces for item in ext.get("deadlines", [])]
    requests = [{"text": text, "document": doc_id} for doc_id, _, ext in pieces for text in ext.get("requests", [])]

    # Alertas: os da sincronização com o DataJud são recalculados pela consulta, não pelas peças.
    for doc_id, _, ext in pieces:
        for alert in ext.get("alerts", []):
            entry = alerts.setdefault((alert["kind"], alert["title"]), {**alert, "documents": []})
            if doc_id not in entry["documents"]:
                entry["documents"].append(doc_id)
    datajud_alerts = [{"documents": [], **a} for a in record.get("alerts", []) if a.get("kind") == "movimentação_nova"]
    # Situação do CNPJ vem de consulta feita pela equipe: recalculada aqui, como os demais alertas da sala.
    cnpj_alerts = cnpjlib.alerts(record.get("cnpj_checks") or {}, parties)

    suppliers = list(dict.fromkeys(p["entity"] for p in parties if p.get("entity_type") == "Supplier"))
    # Contrato informado pela equipe prevalece sobre a ligação automática do mesmo contrato.
    links = {}
    for cid in profile.get("contracts") or []:
        if s.get("contracts", cid):
            links[cid] = {"id": cid, "reason": "Contrato informado na ficha", "method": "informado pela equipe",
                          "document": None}
    for doc_id, _, ext in pieces:
        for cid in ext.get("contracts_cited", []):
            if cid not in links and s.get("contracts", cid):
                links[cid] = {"id": cid, "reason": "Contrato citado na peça", "method": "menção explícita",
                              "document": doc_id}
    for contract in s.all("contracts"):
        supplier = contract["supplier"]
        if contract["id"] in links or supplier not in suppliers or contract["status"] != "em revisão":
            continue
        holders = [doc for p in parties if p.get("entity") == supplier for doc in p["documents"]]
        links[contract["id"]] = {"id": contract["id"], "reason": f"Contrato em revisão com {supplier}, parte no processo",
                                 "method": "parte em comum", "document": holders[0] if holders else None}
        title_text = f"{supplier} tem o contrato {contract['id']} em revisão"
        alerts[("contrato_em_revisao", title_text)] = {
            "level": "média", "kind": "contrato_em_revisao", "contract": contract["id"], "title": title_text,
            "detail": "As teses deste processo podem afetar a negociação em curso.", "documents": list(dict.fromkeys(holders))}

    events = [{"date": e["date"], "text": e["text"], "document": doc_id, "source": "peça"}
              for doc_id, _, ext in pieces for e in ext.get("timeline", [])]
    events += [{"date": m["filed"], "text": f"Protocolo: {m['piece']}", "document": doc_id, "source": "protocolo"}
               for doc_id, m, _ in pieces if m.get("filed")]
    events += [{"date": move["data"][:10], "text": move["nome"], "document": None, "source": "datajud"}
               for move in record.get("movements", []) if move.get("data")]
    timeline, seen = [], set()
    for event in sorted(events, key=lambda e: e["date"]):
        if (event["date"], event["text"]) not in seen:
            seen.add((event["date"], event["text"]))
            timeline.append(event)

    piece_ids = {doc_id for doc_id, _, _ in pieces}
    for edge in s.all("relationships"):
        if (edge["source"] == process_id and edge["type"] in ROOM_EDGES) or (
                edge["type"] == "DOCUMENT_CITES_NORM" and edge["source"] in piece_ids):
            s.drop("relationships", edge["id"])
    for item in norms:
        if item["places"] and s.norm(item["id"]):
            place = item["places"][0]
            s.edge(process_id, item["id"], "CASE_CITES_NORM", place["document"], place["section"], method="extração")
            cite_from_pieces(s, item)
    for item in precedents:
        if item.get("id") and item["places"] and s.norm(item["id"]):
            place = item["places"][0]
            s.edge(process_id, item["id"], "CASE_CITES_PRECEDENT", place["document"], place["section"], method="extração")
            cite_from_pieces(s, item)
    for party in parties:
        if party.get("entity"):
            doc_id = party["documents"][0] if party["documents"] else None
            s.edge(process_id, party["entity"], "CASE_INVOLVES_PARTY", doc_id,
                   locate(s, doc_id, party["name"]) if doc_id else None, method="extração")
    for link in links.values():
        section = locate(s, link["document"], link["id"]) if link["document"] and link["method"] == "menção explícita" else None
        s.edge(process_id, link["id"], "CASE_RELATES_TO_CONTRACT", link["document"], section, method=link["method"])

    # Cliente: o polo segue a primeira parte cliente quando ainda não há polo; o nome deriva das partes declaradas.
    client = dict(record.get("client") or {"side": None, "party": None})
    clients = [p for p in declared if p.get("client")]
    if clients and not client.get("side"):
        client["side"] = clients[0]["side"]
    client["party"] = " e ".join(p["name"] for p in clients) or None

    label = node_label(process_id, number)
    s.node(process_id, "LegalCase", label, number=number, classe=classe)
    outdated = bool(record.get("consistency")) if changed else bool(record.get("consistency_outdated"))
    record = save(s, process_id, number=number, cnj=cnj, numbers=numbers, court=court, classe=classe, value=value,
                  title=title, client=client, parties=parties, norms=norms, precedents=precedents,
                  unresolved=unresolved,
                  alerts=sorted([*datajud_alerts, *cnpj_alerts, *alerts.values()], key=lambda a: LEVEL_ORDER.get(a["level"], 3)),
                  timeline=timeline[:200], deadlines=deadlines, requests=requests, suppliers=suppliers,
                  contracts=list(links), contract_links=[{"id": link["id"], "reason": link["reason"], "method": link["method"]}
                                                         for link in links.values()],
                  synthetic=bool(record.get("synthetic") or any(meta(d).get("synthetic") for d in docs)),
                  corpus=bool(s.corpus), updated=today(), consistency_outdated=outdated)
    # Prazos das decisões (peças de juízo) viram propostas de tarefa; idempotente.
    tasklib.suggest(s, record)
    return record


def cite_from_pieces(s, item):
    """Liga cada peça à norma ou ao precedente que ela cita, na primeira seção em que aparece. A aresta da sala
    (`CASE_CITES_*`) continua como resumo; a da peça diz quem cita o quê no grafo."""
    first = {}
    for place in item["places"]:
        first.setdefault(place["document"], place["section"])
    for doc_id, section in first.items():
        s.edge(doc_id, item["id"], "DOCUMENT_CITES_NORM", doc_id, section, method="extração")


def merge_items(pieces, field, key):
    """Itens de todas as peças sem repetição pela chave. Cada item guarda as peças e os lugares (seção) onde aparece."""
    merged = {}
    for doc_id, _, ext in pieces:
        for item in ext.get(field, []):
            entry = merged.setdefault(key(item), {**item, "documents": [], "places": []})
            if doc_id not in entry["documents"]:
                entry["documents"].append(doc_id)
            for section in item.get("sections") or []:
                place = {"document": doc_id, "section": section}
                if place not in entry["places"]:
                    entry["places"].append(place)
    return list(merged.values())


def update_piece(s, process_id, doc_id, changes, actor="mariana"):
    """Corrige tipo, polo ou data de protocolo. Só os campos enviados mudam; `None` limpa o campo."""
    doc = s.get("documents", doc_id)
    current = meta(doc)
    piece = changes.get("piece", current.get("piece"))
    side = changes.get("side", current.get("side"))
    filed = changes.get("filed", current.get("filed"))
    piece, side, filed = check_piece(piece, side, filed)
    # Todo PATCH confere a peça; só `reviewed: false` a deixa pendente.
    reviewed = changes.get("reviewed") is not False
    s.put("documents", doc_id, **{**{k: v for k, v in doc.items() if k != "id"},
                                  "metadata": {**current, "piece": piece or "outra", "side": side, "filed": filed,
                                               "reviewed": reviewed}})
    s.audit("Peça atualizada", doc_id, actor, f"{piece or 'outra'} · {side or 'sem polo'} · {filed or 'sem data'}")
    return refresh(s, process_id)


def remove_document(s, process_id, doc_id, actor="mariana"):
    """Tira uma peça da sala e recalcula. Peça citada em decisão, exceção, aprovação ou versão contratual não sai."""
    if s.referenced(doc_id):
        raise UploadError(409, "Documento citado em decisão, exceção, aprovação ou versão contratual. Não pode ser removido.")
    record = s.get("processes", process_id)
    doc = s.get("documents", doc_id)
    s.drop_document(doc_id)
    save(s, process_id, documents=[d for d in record.get("documents", []) if d != doc_id])
    s.audit("Peça removida", doc_id, actor, doc["title"] if doc else doc_id)
    return refresh(s, process_id)


def detach(s, record, actor="mariana"):
    """Remove a sala, todas as peças e as relações delas. As normas do acervo são mantidas."""
    pid = record["id"]
    for doc_id in record.get("documents", []):
        if s.get("documents", doc_id):
            s.drop_document(doc_id)
    for edge in s.all("relationships"):
        if pid in (edge["source"], edge["target"]):
            s.drop("relationships", edge["id"])
    s.drop("entities", pid)
    s.drop("processes", pid)
    s.audit("Processo removido", pid, actor, record.get("number") or record["title"])


def case_documents(s, record):
    """Uma linha por peça, na ordem dos autos, para a lista de peças da sala. `summary` é o resumo por IA só quando
    ele foi feito sobre o texto atual da peça; resumo de versão antiga não aparece."""
    alerts = record.get("alerts", [])
    rows = []
    for doc in ordered(s, record):
        digest = s.get("digests", f"{doc['id']}:{PROMPT_VERSION}")
        current = digest if digest and digest["hash"] == doc["hash"] else None
        rows.append({"id": doc["id"], "title": doc["title"], "piece": meta(doc).get("piece"),
                     "side": meta(doc).get("side"), "filed": meta(doc).get("filed"), "format": meta(doc).get("format"),
                     "pages": meta(doc).get("pages"), "chars": meta(doc).get("chars"),
                     "alerts": sum(doc["id"] in a.get("documents", []) for a in alerts),
                     "synthetic": bool(meta(doc).get("synthetic")), "reviewed": bool(meta(doc).get("reviewed")),
                     "summary": {"answer": current["answer"], "date": current["date"]} if current else None})
    return rows


def migrate(s):
    """Converte registro de peça única (campo `document`) em sala. Idempotente: registros já convertidos ficam."""
    for record in s.all("processes"):
        if "documents" in record:
            continue
        pid, doc_id = record["id"], record.get("document")
        doc = s.get("documents", doc_id) if doc_id else None
        documents = []
        if doc:
            piece = record.get("piece") or "outra"
            extraction = {"number": record.get("number"), "cnj": record.get("cnj"), "numbers": record.get("numbers", []),
                          "piece": piece, "classe": record.get("classe"), "parties": record.get("parties", []),
                          "value": record.get("value"), "timeline": record.get("timeline", []),
                          "deadlines": record.get("deadlines", []), "requests": record.get("requests", []),
                          "norms": record.get("norms", []), "precedents": record.get("precedents", []),
                          "unresolved": record.get("unresolved", []),
                          "alerts": [a for a in record.get("alerts", [])
                                     if a.get("kind") not in ("movimentação_nova", "contrato_em_revisao")],
                          "contracts_cited": [link["id"] for link in record.get("contract_links", [])
                                              if link.get("method") == "menção explícita"]}
            metadata = {**meta(doc), "process": pid, "classification": "processo", "piece": piece,
                        "side": default_side(piece), "filed": None, "pages": record.get("pages"),
                        "chars": record.get("chars"), "format": meta(doc).get("format") or record.get("format"),
                        "file": meta(doc).get("file") or record.get("file"), "extraction": extraction}
            s.put("documents", doc_id, **{**{k: v for k, v in doc.items() if k != "id"}, "metadata": metadata})
            s.drop("relationships", f"{doc_id}/DOCUMENT_SUPPORTS/{pid}")
            documents = [doc_id]
        save(s, pid, documents=documents, title_auto=False, number_manual=bool(record.get("number")),
             client={"side": None, "party": None}, secret=False,
             members=sorted(role for role, items in permissions.DEFAULT.items() if "process:write" in items))
        refresh(s, pid, changed=False)
        if doc:
            s.edge(pid, doc_id, "CASE_HAS_DOCUMENT", doc_id, method="extração")


def summary(p):
    levels = [a["level"] for a in p.get("alerts", [])]
    return {**{k: p.get(k) for k in ("id", "title", "number", "classe", "court", "value", "parties",
                                     "contracts", "suppliers", "date", "updated", "synthetic", "secret", "client",
                                     "consistency_outdated")},
            "phase": (p.get("profile") or {}).get("phase"),
            "court_unit": (p.get("profile") or {}).get("court_unit"),
            "documents": len(p.get("documents", [])),
            "valid": bool(p.get("cnj") and p["cnj"]["valid"]),
            "alerts": {"alta": levels.count("alta"), "média": levels.count("média"), "info": levels.count("info")}}


def similar(s, record):
    """Processos que citam as mesmas normas ou precedentes ou envolvem o mesmo fornecedor."""
    labels = {n["id"]: n["short"] for n in record["norms"]} | {p["id"]: p["label"] for p in record["precedents"]}
    mine = set(labels)
    out = []
    for other in s.all("processes"):
        if other["id"] == record["id"]:
            continue
        theirs = {n["id"] for n in other["norms"]} | {p["id"] for p in other["precedents"]}
        shared, both = mine & theirs, set(record["suppliers"]) & set(other["suppliers"])
        if shared or both:
            out.append({"id": other["id"], "number": other.get("number"), "classe": other.get("classe"),
                        "title": other["title"], "shared": [labels[i] for i in sorted(shared)], "parties": sorted(both),
                        "score": round(len(shared) / max(len(mine | theirs), 1) + .5 * bool(both), 3)})
    return sorted(out, key=lambda item: -item["score"])[:5]


def case_law(s, record, mode, limit=18):
    """Dispositivos e precedentes para a análise, achados pelo grafo a partir do nó do processo.

    Caminhos: processo → cita → norma → artigo citado (revogadas primeiro, com a norma sucessora);
    processo → cita → precedente; para teses e providências, artigos das normas citadas sobre o tema
    do modo; e processo → contrato relacionado ← regra → fundamento legal → artigo. Os citados ocupam
    no máximo `limit - 6` vagas, para sobrar espaço aos outros caminhos. Cada item traz os passos do
    caminho para a interface mostrar de onde a lei veio.
    """
    pid = record["id"]
    edges = s.all("relationships")
    outgoing = defaultdict(list)
    for e in edges:
        outgoing[e["source"]].append(e)
    norms = {n["id"]: n for n in record["norms"]}
    buckets = {origin: [] for origin in ("citado", "precedente", "relacionado", "regra")}
    seen = set()

    def step(kind, id, label, reverse=False):
        return {"type": kind, "reverse": reverse, "id": id, "label": label}

    def add(origin, ref, title, text, status, steps):
        if (ref["id"], ref["section"]) not in seen:
            seen.add((ref["id"], ref["section"]))
            buckets["citado" if origin == "sucessor" else origin].append({
                "origin": origin, "ref": ref, "title": title, "text": text, "steps": steps,
                "status": f"{ORIGINS[origin]} · {status}"})

    def article_step(norm, label):
        return step("NORM_HAS_ARTICLE", f"{norm}#{label}", label)

    cited = sorted((e for e in outgoing[pid] if e["type"] == "CASE_CITES_NORM" and e["target"] in norms),
                   key=lambda e: not norms[e["target"]]["revogada"])
    for e in cited:
        n = norms[e["target"]]
        path = [step("CASE_CITES_NORM", n["id"], n["short"])]
        for a in n["articles"]:
            if a.get("text"):
                add("citado", {"id": n["id"], "section": a["label"]}, f"{n['short']} · {a['label']}",
                    f"{n['label']} · {a['label']}\n{a['text']}", n["status"], path + [article_step(n["id"], a["label"])])
        successor = n.get("successor")
        body = find_article(s.corpus.articles(successor["id"]), successor["article"]) if successor and s.corpus else None
        if body:
            add("sucessor", {"id": successor["id"], "section": successor["article"]},
                f"{successor['short']} · {successor['article']}",
                f"{successor['label']} · {successor['article']}\n{clean(body, 900)}", f"substitui {n['short']}",
                path + [step("NORM_REVOKES_NORM", successor["id"], successor["short"], reverse=True),
                        article_step(successor["id"], successor["article"])])
    precedents = {p["id"]: p for p in record["precedents"]}
    for e in outgoing[pid]:
        p = precedents.get(e["target"]) if e["type"] == "CASE_CITES_PRECEDENT" else None
        if p:
            add("precedente", {"id": p["id"], "section": None}, p["label"], f"{p['label']}\n{p['text']}", p["status"],
                [step("CASE_CITES_PRECEDENT", p["id"], p["label"])])
    if mode != "resumo" and s.corpus:
        found = basis(s.corpus)
        rules = {r["key"]: r for r in live_rules(s)}
        applies = defaultdict(list)
        for e in edges:
            if e["type"] == "RULE_APPLIES_TO" and e["source"] in rules:
                applies[e["target"]].append(e["source"])
        # Contratos em revisão primeiro: o caminho exibido passa pela negociação em curso.
        related = sorted((e for e in outgoing[pid] if e["type"] == "CASE_RELATES_TO_CONTRACT"),
                         key=lambda e: (s.get("contracts", e["target"]) or {}).get("status") != "em revisão")
        for e in related:
            for key in dict.fromkeys(applies[e["target"]]):
                rule = rules[key]
                for link in outgoing[key]:
                    if link["type"] != "RULE_BASED_ON_NORM":
                        continue
                    for item in found.get(rule["field"], []):
                        if item["norm"] == link["target"] and item["text"]:
                            add("regra", {"id": item["norm"], "section": item["article"]},
                                f"{item['short']} · {item['article']}",
                                f"{item['label']} · {item['article']}\n{item['text']}", item["status"],
                                [step("CASE_RELATES_TO_CONTRACT", e["target"], e["target"]),
                                 step("RULE_APPLIES_TO", key, rule["name"], reverse=True),
                                 step("RULE_BASED_ON_NORM", item["norm"], item["short"]),
                                 article_step(item["norm"], item["article"])])
    if mode in RELATED_TERMS and s.corpus:
        base = set(tokens(RELATED_TERMS[mode]))
        # Só artigos que cobrem boa parte do tema; sem isso, a busca devolve dispositivos alheios ao caso.
        need = max(3, ceil(.35 * len(base)))
        for e in cited:
            n = norms[e["target"]]
            if n["revogada"]:
                continue
            ranked = sorted(((matched, score, label) for score, matched, label
                             in rank_articles(s.corpus, n["id"], base, {}, base)[:12]
                             if matched >= need and score >= 8), reverse=True)
            # Um segundo artigo da mesma norma só entra se cobrir o tema quase tanto quanto o primeiro.
            for _, _, label in [r for r in ranked[:2] if r[0] >= ranked[0][0] - 1]:
                body = find_article(s.corpus.articles(n["id"]), label)
                add("relacionado", {"id": n["id"], "section": label}, f"{n['short']} · {label}",
                    f"{n['label']} · {label}\n{clean(body, 900)}", n["status"],
                    [step("CASE_CITES_NORM", n["id"], n["short"]), article_step(n["id"], label)])
    items = buckets["citado"][:limit - 6] + buckets["precedente"][:3] + buckets["relacionado"][:4]
    return items + buckets["regra"][:limit - len(items)]


def unverified(s, record, answer, documents):
    """Leis e precedentes que a resposta menciona sem que estejam nas fontes LEX nem na peça."""
    if not s.corpus:
        return []
    refs = [d["ref"] for d in documents if d.get("ref")]
    allowed = {(r["id"], r["section"]) for r in refs} | {(n["id"], a["label"]) for n in record["norms"]
                                                          for a in n["articles"]}
    known = {r["id"] for r in refs} | {n["id"] for n in record["norms"]}
    piece = "\n".join(s.get("documents", doc_id)["content"] for doc_id in record.get("documents", []))

    def key(text):
        # "Súmula nº 54 do STJ" e "súmula 54" contam como o mesmo precedente.
        number = re.search(r"\d[\d.]*", text)
        return normalize(text).split()[0], int(number[0].replace(".", "")) if number else None

    cited_precedents = {key(p["text"]) for p in references(piece)[1]}
    cited_precedents |= {key(d["title"]) for d in documents if d.get("origin") == "precedente"}
    norms, precedents = references(answer)
    resolved = s.corpus.resolve(n["ref"] for n in norms if n["ref"][0] != "cf")
    out = []
    for n in norms:
        id = CF if n["ref"][0] == "cf" else resolved.get(n["ref"])
        if not n["articles"]:
            if id not in known:
                out.append(n["text"])
            continue
        out += [f"{n['text']}, {label}" for label in n["articles"] if (id, label) not in allowed]
    out += [p["text"] for p in precedents if key(p["text"]) not in cited_precedents]
    return list(dict.fromkeys(out))


def piece_title(doc):
    """Título da peça nas fontes: tipo · polo · protocolo."""
    info = meta(doc)
    return f"{info.get('piece') or 'outra'} · {info.get('side') or 'sem polo'} · {info.get('filed') or 'sem data'}"


def scope_pieces(s, record, scope, selected=None):
    """Peças do escopo, na ordem do processo. `desde_ultima_decisao` vai da última peça de juízo em diante, com ela."""
    docs = ordered(s, record)
    if scope == "selecao":
        wanted = set(selected or [])
        return [d for d in docs if d["id"] in wanted]
    if scope == "desde_ultima_decisao":
        judged = [i for i, d in enumerate(docs) if meta(d).get("side") == "Juízo"]
        return docs[judged[-1]:] if judged else []
    return docs


def scope_checked(s, record, scope, selected=None):
    """Escopo validado para uma análise: só peças da sala e nunca vazio."""
    if scope not in SCOPES:
        raise UploadError(422, "Escopo de análise desconhecido.")
    if scope == "selecao":
        if not selected:
            raise UploadError(422, "Escolha ao menos uma peça da sala.")
        if any(doc not in record.get("documents", []) for doc in selected):
            raise UploadError(422, "Peça indicada não está nesta sala.")
    docs = scope_pieces(s, record, scope, selected)
    if not docs:
        raise UploadError(409, "A sala não tem peça de juízo para este escopo." if scope == "desde_ultima_decisao"
                          else "Nenhuma peça no escopo escolhido.")
    return docs


def snapshot(docs):
    """Peças usadas e o hash de cada uma: a análise fica desatualizada quando uma muda ou sai do escopo."""
    return sorted(({"id": d["id"], "hash": d["hash"]} for d in docs), key=lambda item: item["id"])


def resolve_mode(record, mode):
    """Modo efetivo. Os apelidos `acusacao` e `defesa` viram `favor_cliente` quando o cliente é, respectivamente, o
    Polo ativo e o Polo passivo; nos outros casos mantêm o texto antigo. Os modos de favor exigem o lado do cliente."""
    if mode not in MODES:
        raise UploadError(422, "Modo de análise desconhecido.")
    client = (record.get("client") or {}).get("side")
    if (mode == "acusacao" and client == "Polo ativo") or (mode == "defesa" and client == "Polo passivo"):
        return "favor_cliente"
    if mode in ("favor_cliente", "favor_adversario") and client not in ("Polo ativo", "Polo passivo"):
        raise UploadError(409, "Defina o lado do cliente para esta análise.")
    return mode


def mode_words(mode):
    return MODE_WORDS.get(mode, 280)


def room_sources(s, record, question, document_ids, budget=24000, k=10):
    """Fontes da sala para uma pergunta: por peça, as seções que melhor respondem (até `k` no total, com no máximo
    SECTION_CHARS cada e `budget` caracteres ao todo). Sem seção que case, cada peça entra com a primeira seção."""
    docs = {d["id"]: d for d in ordered(s, record) if d["id"] in set(document_ids)}
    hits = search_sections(s, question, list(docs), k=k)
    if not hits:
        hits = [(doc_id, next(iter(doc["sections"])), doc["sections"][next(iter(doc["sections"]))], 0.0)
                for doc_id, doc in docs.items() if doc["sections"]]
    left, chosen = budget, defaultdict(list)
    for doc_id, section, text, _ in hits:
        body = text[:SECTION_CHARS]
        cost = len(section) + len(body) + 8
        if cost <= left:
            chosen[doc_id].append((section, body))
            left -= cost
    out = []
    for doc_id, doc in docs.items():
        if doc_id not in chosen:
            continue
        order = {name: i for i, name in enumerate(doc["sections"])}
        parts = sorted(chosen[doc_id], key=lambda item: order.get(item[0], 0))
        content = "\n\n".join(f"### {section}\n{body}" for section, body in parts)
        out.append({"id": doc_id, "title": piece_title(doc), "status": "peça processual anexada", "content": content,
                    "limit": len(content)})
    return out


def digest_source(doc):
    """A própria peça, como única fonte do resumo, até DIGEST_CHARS caracteres."""
    return [{"id": doc["id"], "title": piece_title(doc), "status": "peça processual anexada",
             "content": doc["content"], "limit": min(len(doc["content"]), DIGEST_CHARS)}]


def piece_summaries(s, docs):
    """Resumos gerados por IA das peças, só os da versão atual do texto."""
    out = []
    for doc in docs:
        digest = s.get("digests", f"{doc['id']}:{PROMPT_VERSION}")
        if digest and digest["hash"] == doc["hash"]:
            out.append({"documento": doc["id"], "titulo": piece_title(doc), "resumo": digest["answer"],
                        "observacao": "gerado por IA a partir da peça; cite a peça, não o resumo"})
    return out


def analysis_sources(s, record, mode, document_ids=None):
    """Fontes da análise: trechos das peças da sala que respondem ao modo (`room_sources`), leis achadas pelo grafo
    (`case_law`) e, no modo de contratos, a versão atual dos contratos com as verificações da revisão. Os fatos trazem
    o lado do cliente, o quadro de argumentos, a última decisão e os resumos das peças."""
    from . import arguments as argslib  # local: arguments importa este módulo
    ids = list(record.get("documents", [])) if document_ids is None else list(document_ids)
    _, text = task(record, mode)
    documents = room_sources(s, record, f"{text} {RELATED_TERMS.get(mode, '')}", ids)
    for i, item in enumerate(case_law(s, record, mode), 1):
        documents.append({"id": f"LEX-{i}", "title": item["title"], "status": item["status"],
                          "content": item["text"], "ref": item["ref"], "origin": item["origin"],
                          "steps": item["steps"]})
    client = record.get("client") or {}
    pieces = [d for d in ordered(s, record) if d["id"] in set(ids)]
    profile = {**EMPTY_PROFILE, **(record.get("profile") or {})}
    facts = {"processo": {**{key: record.get(key) for key in ("number", "classe", "court", "value", "deadlines", "requests")},
                          "parties": ai_parties(record)},
             "resumo_do_processo": summary_text(record),
             "numero_cnj_valido": bool(record.get("cnj") and record["cnj"]["valid"]),
             "alertas_de_citacao": [a["title"] for a in record["alerts"]],
             "contratos_relacionados": record.get("contract_links", []),
             "lado_do_cliente": {"polo": client.get("side"), "parte": client.get("party")} if client.get("side") else None,
             "quadro_de_argumentos": argslib.quadro(s, record, unanswered=mode == "responder"),
             "resumos_das_pecas": piece_summaries(s, pieces)}
    # Sem isto o modelo atribui à parte contrária as citações feitas na própria peça: cada peça traz o polo que a apresenta.
    presented = []
    for doc in pieces:
        side = meta(doc).get("side")
        names = [p["name"] for p in record.get("parties", []) if p.get("side") == side]
        if side in ("Polo ativo", "Polo passivo") and names:
            presented.append({"documento": doc["id"], "apresentada_por": f"{side}: {' e '.join(names)}"})
    facts["quem_apresentou_cada_peca"] = presented
    # Ficha: área, fase e risco. O objetivo só vai quando a equipe liberou o uso pela IA. A provisão nunca vai.
    ficha = {"area": profile["area"], "phase": profile["phase"], "risk": profile["risk"]}
    if profile.get("objective") and profile.get("objective_ai", True):
        ficha["objective"] = profile["objective"]
    facts["ficha_do_caso"] = ficha
    # Só notas que a equipe liberou para a IA (`ai`) entram; as demais ficam fora de qualquer fonte.
    ai_notes = notelib.for_ai(s, record)
    if ai_notes:
        facts["notas_da_equipe"] = ai_notes
    judged = [d for d in pieces if meta(d).get("side") == "Juízo"]
    if judged:
        last = judged[-1]
        digest = s.get("digests", f"{last['id']}:{PROMPT_VERSION}")
        fresh = digest if digest and digest["hash"] == last["hash"] else None
        facts["ultima_decisao"] = {"documento": last["id"], "titulo": piece_title(last),
                                   "resumo": fresh["answer"] if fresh else None,
                                   "trecho": None if fresh else last["content"][:1200]}
    if mode == "contratos":
        checks = []
        for id in record["contracts"]:
            contract = s.get("contracts", id)
            version = s.get("contract_versions", contract["current"])
            current = s.get("documents", version["document"])
            documents.append({"id": current["id"], "title": current["title"], "status": "versão contratual atual",
                              "content": current["content"]})
            checks += [{"contrato": id, "regra": f["name"], "status": f["status"], "valor": f["actual"],
                        "esperado": f["expected"]}
                       for f in s.all("findings") if f["run"] == contract.get("review")]
        facts["verificacoes_da_revisao"] = checks
    return documents, facts


def task(record, mode):
    """Título e instrução do modo, com os nomes das partes de cada polo e, quando há lado do cliente, de cliente e
    adversário."""
    title, text = MODES[mode]
    names = {side: " e ".join(p["name"] for p in record.get("parties", []) if (p["side"] == "Polo ativo") == active)
             or "não identificado" for side, active in (("ativo", True), ("passivo", False))}
    client = (record.get("client") or {}).get("side")
    if client in ("Polo ativo", "Polo passivo"):
        mine, theirs = (names["ativo"], names["passivo"]) if client == "Polo ativo" else (names["passivo"], names["ativo"])
    else:
        mine = theirs = "não definido"
    names |= {"cliente": mine, "adversario": theirs}
    return title.format(**names), text.format(**names)
