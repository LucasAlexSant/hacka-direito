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

from .config import ROOT
from .legal import CF, basis, clean, find_article, rank_articles, references, summary_text, verify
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
          ("decisão interlocutória", r"\bdecis[ãa]o\s+interlocut[óo]ria\b"), ("movimentação processual", r"^MOVIMENTOS$")]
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
}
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


def read(name, payload):
    """Texto da peça e, para PDF, o texto de cada página."""
    ext = PureWindowsPath(name).suffix.lower()
    if ext not in FORMATS:
        raise UploadError(415, "Envie PDF, TXT, Markdown ou JSON.")
    if ext == ".pdf":
        pages = pdf_pages(payload)
        text = "\n\n".join(pages)
        if len(text.strip()) < 40:
            raise UploadError(422, "O PDF não tem camada de texto (provavelmente digitalizado). Envie uma versão pesquisável.")
        return text, pages
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = payload.decode("cp1252", errors="replace")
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


def attach(s, name, text, fmt, size, pages=None, actor="mariana", synthetic=False):
    """Registra a peça como documento e o processo como nó `LegalCase` ligado ao grafo."""
    text = text.replace("\r\n", "\n").replace("\x00", "")[:MAX_CHARS]
    digest = hashlib.sha256(text.encode()).hexdigest()[:10]
    pid, doc = f"PROC-{digest}", f"DOC-PROC-{digest}"
    sections = split(text, pages)
    info = extract(text, sections)
    checked = verify(s.corpus, sections)
    number = info["number"]
    title = " · ".join(x for x in ((info["piece"] or "Peça processual").capitalize(), number or name) if x)
    s.ingest(doc, sections, content=text, method="extração", title=title[:255], source="upload",
             type="Processo judicial", author=next((p["name"] for p in info["parties"]), "Não identificado"),
             date=today(), start=None, end=None, status="anexado", version=1, authority=1,
             metadata={"format": fmt, "bytes": size, "process": pid, "classification": "processo",
                       "file": name, **({"synthetic": True} if synthetic else {})})
    s.node(pid, "LegalCase", f"Processo {number}" if number else title, document=doc, number=number,
           classe=info["classe"])
    first = next(iter(sections))
    s.edge(doc, pid, "DOCUMENT_SUPPORTS", doc, first, method="extração")
    for item in checked["norms"]:
        if s.norm(item["id"]):
            s.edge(pid, item["id"], "CASE_CITES_NORM", doc, item["sections"][0], method="extração")
    for item in checked["precedents"]:
        if s.norm(item["id"]):
            s.edge(pid, item["id"], "CASE_CITES_PRECEDENT", doc, item["sections"][0], method="extração")

    def where(value):
        needle = normalize(value)
        return next((k for k, v in sections.items() if needle in normalize(v)), first)

    entities = [n for n in s.all("entities") if n["type"] in ("Supplier", "Organization")]
    suppliers = []
    for party in info["parties"]:
        plain = normalize(party["name"])
        for node in entities:
            label = normalize(node["label"])
            key = label.split()[0] if node["type"] == "Organization" else label
            if len(key) >= 4 and re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", plain):
                party.update(entity=node["id"], entity_type=node["type"])
                s.edge(pid, node["id"], "CASE_INVOLVES_PARTY", doc, where(party["name"]), method="extração")
                if node["type"] == "Supplier":
                    suppliers.append(node["id"])
                break
    links = {}
    explicit = set(re.findall(r"\bCTR-\d{4}-\d{3}\b", text))
    for contract in s.all("contracts"):
        if contract["id"] in explicit:
            links[contract["id"]] = ("Contrato citado na peça", "menção explícita")
        elif contract["supplier"] in suppliers and contract["status"] == "em revisão":
            links[contract["id"]] = (f"Contrato em revisão com {contract['supplier']}, parte no processo",
                                     "parte em comum")
    alerts = list(checked["alerts"])
    if info["cnj"] and not info["cnj"]["valid"]:
        alerts.insert(0, {"level": "alta", "kind": "cnj_invalido", "section": where(info["cnj"]["number"][:7]),
                          "title": f"Número {info['cnj']['number']}: dígito verificador inválido",
                          "detail": f"Pelo módulo 97 da Resolução CNJ 65/2008, o dígito esperado é "
                                    f"{info['cnj']['expected_check']}. Confira o número antes de peticionar."})
    for id, (_reason, method) in links.items():
        s.edge(pid, id, "CASE_RELATES_TO_CONTRACT", doc, where(id) if id in explicit else first, method=method)
        if method == "parte em comum":
            alerts.append({"level": "média", "kind": "contrato_em_revisao", "contract": id,
                           "title": f"{s.get('contracts', id)['supplier']} tem o contrato {id} em revisão",
                           "detail": "As teses deste processo podem afetar a negociação em curso."})
    record = s.put("processes", pid, document=doc, title=title, file=name, format=fmt, bytes=size,
                   pages=len(pages) if pages else None, chars=len(text), sections=list(sections),
                   date=today(), actor=actor, synthetic=synthetic, corpus=bool(s.corpus), **info,
                   court=info["cnj"]["court"] if info["cnj"] else None,
                   norms=checked["norms"], precedents=checked["precedents"], unresolved=checked["unresolved"],
                   alerts=alerts, suppliers=list(dict.fromkeys(suppliers)), contracts=list(links),
                   contract_links=[{"id": id, "reason": reason, "method": method}
                                   for id, (reason, method) in links.items()])
    s.audit("Processo anexado", pid, actor, f"{number or name} · {len(alerts)} alertas")
    return record


def detach(s, record, actor="mariana"):
    """Remove o processo, a peça que o originou e as relações de ambos. As normas do acervo são mantidas."""
    pid = record["id"]
    for edge in s.all("relationships"):
        if pid in (edge["source"], edge["target"]):
            s.drop("relationships", edge["id"])
    s.drop("entities", pid)
    s.drop("processes", pid)
    s.drop_document(record["document"])
    s.audit("Processo removido", pid, actor, record.get("number") or record["title"])


def summary(p):
    levels = [a["level"] for a in p.get("alerts", [])]
    return {**{k: p.get(k) for k in ("id", "title", "number", "classe", "piece", "court", "value", "parties",
                                     "contracts", "suppliers", "document", "date", "synthetic")},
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
    piece = s.get("documents", record["document"])["content"]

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


def analysis_sources(s, record, mode):
    """Fontes para a análise: a peça, as leis achadas pelo grafo (`case_law`) e, no modo de contratos,
    a versão atual dos contratos relacionados com as verificações da revisão."""
    doc = s.get("documents", record["document"])
    documents = [{"id": doc["id"], "title": doc["title"], "status": "peça processual anexada",
                  "content": summary_text(record) + "\n\n" + doc["content"]}]
    for i, item in enumerate(case_law(s, record, mode), 1):
        documents.append({"id": f"LEX-{i}", "title": item["title"], "status": item["status"],
                          "content": item["text"], "ref": item["ref"], "origin": item["origin"],
                          "steps": item["steps"]})
    facts = {"processo": {key: record.get(key) for key in ("number", "piece", "classe", "court", "value", "parties",
                                                            "deadlines", "requests")},
             "numero_cnj_valido": bool(record.get("cnj") and record["cnj"]["valid"]),
             "alertas_de_citacao": [a["title"] for a in record["alerts"]],
             "contratos_relacionados": record.get("contract_links", [])}
    side = AUTHOR.get(record.get("piece"))
    names = [p["name"] for p in record.get("parties", []) if p["side"] == side]
    if side and names:
        # Sem isto o modelo atribui à parte contrária as citações feitas na própria peça.
        facts["peca_apresentada_por"] = f"{side}: {' e '.join(names)}"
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
    """Título e instrução do modo, com os nomes das partes de cada polo."""
    title, text = MODES[mode]
    names = {side: " e ".join(p["name"] for p in record.get("parties", []) if (p["side"] == "Polo ativo") == active)
             or "não identificado" for side, active in (("ativo", True), ("passivo", False))}
    return title, text.format(**names)
