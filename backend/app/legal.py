"""Camada jurídica sobre o acervo normativo.

Liga as regras internas aos dispositivos de lei que as fundamentam, extrai de textos livres
(processos, perguntas) as citações de normas com artigo e de precedentes, confere cada citação no
acervo e monta trechos de lei (`LEX-n`) como fontes para a IA. Sem acervo, tudo devolve vazio.
"""
import re
from collections import Counter
from functools import lru_cache
from math import ceil, log

from . import permissions
from .corpus import ALIASES, CITATION, PREFIX, citations, full_year, number
from .rules import live_rules
from .store import normalize, tokens

CF = "lex:constituicao"
# Dispositivos que fundamentam cada regra interna (campo da regra → norma, artigos, resumo).
BASIS = {
    "penalty": [("Lei nº 10.406/2002", ("Art. 412", "Art. 413"),
                 "Cláusula penal: não pode exceder a obrigação principal e pode ser reduzida pelo juiz.")],
    "annex": [("Lei nº 13.709/2018", ("Art. 39",),
               "O operador trata dados segundo as instruções do controlador.")],
    "incident": [("Lei nº 13.709/2018", ("Art. 48",),
                  "O controlador comunica incidentes de segurança à ANPD e ao titular.")],
    "security": [("Lei nº 13.709/2018", ("Art. 46",),
                  "Agentes de tratamento adotam medidas de segurança técnicas e administrativas.")],
    "encryption": [("Lei nº 13.709/2018", ("Art. 46",),
                    "Medidas técnicas aptas a proteger os dados pessoais.")],
    "access": [("Lei nº 13.709/2018", ("Art. 46", "Art. 47"),
                "Proteção contra acessos não autorizados e dever de segurança de quem intervém no tratamento.")],
    "owner": [("Lei nº 13.709/2018", ("Art. 47",),
               "Quem intervém no tratamento deve garantir a segurança da informação.")],
}
# Termos da pergunta que indicam o tema de cada regra.
FIELD_TERMS = {
    "penalty": ("multa", "penal", "inadimpl", "penalidade"),
    "annex": ("anexo", "operador", "controlador", "tratamento de dados"),
    "incident": ("incidente", "vazamento", "comunica", "notifica"),
    "security": ("seguranca",), "encryption": ("criptograf",), "access": ("acesso",),
    "owner": ("responsavel por seguranca", "responsavel por incidente"),
}
PRIVACY = ("protecao de dados", "privacidade", "dados pessoais", "lgpd")
EXPAND = {"multa": "clausula penal penalidade", "incidente": "incidente seguranca comunicar",
          "vazamento": "incidente seguranca", "rescisao": "resolucao", "indenizacao": "perdas danos",
          "juros": "juros mora", "prazo": "prazo", "dados": "dados pessoais tratamento"}
STOP = set("""a o as os de da do das dos e em no na nos nas um uma para por com que qual quais quem como
sobre ao aos se ser sao foi pode podem deve devem esta este essa esse isso novo nova contrato contratos
aplicada aplicado aplicar aplicavel ha tem ter mais menos ou ja nao sim lei art artigo""".split())
# Normas substituídas por códigos posteriores, com o dispositivo que as revogou.
SUCCESSORS = {
    ("lei", 3071): ("Lei nº 10.406/2002", "Art. 2.045"),
    ("lei", 5869): ("Lei nº 13.105/2015", "Art. 1.046"),
    ("lei", 8666): ("Lei nº 14.133/2021", "Art. 193"),
    ("dl", 7661): ("Lei nº 11.101/2005", "Art. 200"),
}
SHORT = {("lei", 10406): "Código Civil", ("lei", 13709): "LGPD", ("lei", 13105): "CPC",
         ("lei", 5869): "CPC/1973", ("lei", 3071): "Código Civil de 1916", ("lei", 8078): "CDC",
         ("dl", 5452): "CLT", ("dl", 2848): "Código Penal", ("lei", 5172): "CTN",
         ("lei", 12965): "Marco Civil da Internet", ("lei", 14133): "Lei de Licitações",
         ("lei", 8666): "Lei nº 8.666/1993", ("cf", 0): "Constituição Federal"}
# Apelidos usados em peças processuais, além dos nomes populares do acervo.
EXTRA_ALIASES = {
    ("codigo civil de 1916", "codigo civil 1916", "codigo civil/1916", "cc/1916", "cc 1916", "cc/16", "cc de 1916",
     "antigo codigo civil"): "Lei nº 3.071/1916",
    ("codigo civil de 2002", "codigo civil 2002", "cc/2002", "cc/02", "novo codigo civil"): "Lei nº 10.406/2002",
    ("codigo de processo civil de 1973", "codigo de processo civil 1973", "cpc/1973", "cpc 1973", "cpc/73",
     "cpc de 1973"): "Lei nº 5.869/1973",
    ("codigo de processo civil de 2015", "codigo de processo civil 2015", "cpc/2015", "cpc 2015", "cpc/15",
     "novo cpc"): "Lei nº 13.105/2015",
}
# Siglas curtas só contam logo após um artigo ("art. 413 do CC").
CONTEXT_ALIASES = {("cc",): "Lei nº 10.406/2002", ("cf",): "Constituição Federal"}

ARTICLE_ITEM = r"\d{1,4}(?:\.\d{3})?(?:[º°]|o(?![a-zà-ú]))?(?:\s*-\s*[A-Z](?![a-z]))?"
ARTICLE_REF = re.compile(
    rf"\bart(?:igo)?s?\.?\s*(?P<list>{ARTICLE_ITEM}(?:\s*(?:,|e|a|ao|até)\s*{ARTICLE_ITEM})*)", re.I)
CONNECTOR = re.compile(r"\s*,?\s*(?:d[oa]s?|de)\s", re.I)
# Fim de frase ou de linha entre o artigo e a norma seguinte: a norma é de outra frase ("inc. II" não conta).
BREAK = re.compile(r"\n|(?<!\binc)(?<!\bal)(?<!\bart)(?<!\barts)[.;!?]\s+[A-ZÀ-Ý#*]")
ARTICLE_PART = re.compile(r"(?P<sep>,|\be\b|\ba\b|\bao\b|\baté\b)?\s*(?P<num>\d{1,4}(?:\.\d{3})?)"
                          r"(?:[º°]|o(?![a-zà-ú]))?(?:\s*-\s*(?P<suffix>[A-Z])(?![a-z]))?", re.I)
PRECEDENT = re.compile(
    r"\b(?P<kind>s[úu]mula\s+vinculante|s[úu]mula|tema\s+de\s+repercuss[ãa]o\s+geral|tema\s+repetitivo|tema"
    r"|ADI|ADPF|ADC|ADO)\s*(?:n[º°o.]*\s*)?(?P<num>\d{1,3}(?:\.\d{3})+|\d{1,5})(?![\d.]\d)"
    r"(?P<tail>(?:(?!s[úu]mula|tema\b)[^.;\n]){0,30}?\b(?P<court>STF|STJ|TST|TNU|TCU|STM)\b)?", re.I)
COURT_PATHS = {"STF": "stf:sumulas:sumula", "STJ": "stj:sumulas:sumula", "TST": "tst:sumulas:sumula",
               "TNU": "tnu:sumulas:sumula", "TCU": "outros-tribunais:tcu:sumula",
               "STM": "outros-tribunais:stm:sumula"}


def formal(citation):
    """Citação formal ("Lei nº 13.709/2018") → (espécie, número, ano)."""
    if normalize(citation).startswith("constituicao"):
        return ("cf", 0, None)
    found = citations(citation)
    return found[0][0], found[0][2], found[0][3]


def _alias_pattern(table):
    names = sorted((n for names in table for n in names), key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(n) for n in names) + r")(?![a-z0-9])")


ALIAS_REFS = {name: formal(citation) for table in (EXTRA_ALIASES, ALIASES, CONTEXT_ALIASES)
              for names, citation in table.items() for name in names}
ALIAS = _alias_pattern({**EXTRA_ALIASES, **ALIASES})
SHORT_ALIAS = _alias_pattern(CONTEXT_ALIASES)


def article_label(number, suffix=None):
    """Rótulo usado nas seções do acervo: Art. 1º … Art. 9º, Art. 10, Art. 2.045, Art. 55-A."""
    text = f"{number}º" if number < 10 else f"{number:,}".replace(",", ".")
    return f"Art. {text}" + (f"-{suffix.upper()}" if suffix else "")


def find_article(articles, label):
    """Texto do artigo no dicionário de seções, tolerando as grafias usuais do acervo."""
    if label in articles:
        return articles[label]
    match = re.fullmatch(r"Art\. ([\d.]+)º?(-[A-Z])?", label)
    if not match:
        return None
    digits, suffix = match[1].replace(".", ""), match[2] or ""
    for variant in (f"Art. {digits}{suffix}", f"Art. {digits}º{suffix}"):
        if variant in articles:
            return articles[variant]
    return None


def clean(text, limit=1500):
    text = re.sub(r"\*{1,2}|_{2,}", "", text or "").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def statement(body, fallback=""):
    """Enunciado de súmula ou tese de tema, a partir do texto do acervo."""
    found = re.search(r"^Enunciado\s*\n(.+?)(?:\n\s*\n|\Z)", body or "", re.M | re.S)
    if found:
        text = " ".join(found[1].split())
        return clean(text.capitalize() if text.isupper() else text, 600)
    for head in ("Tese", "Questão", "Ementa"):
        found = re.search(rf"^##\s+{head}\s*\n+(.+?)(?:\n##\s|\Z)", body or "", re.M | re.S)
        if found and normalize(found[1].strip()) not in ("", "nao informado"):
            return clean(found[1], 600)
    return clean(fallback, 600)


def short(node):
    key = (node.get("kind"), node.get("num"))
    return SHORT.get(key) or node.get("titulo") or node.get("label") or node["id"]


def status(node):
    if not node:
        return "não localizada no acervo"
    if node.get("revogada"):
        return "revogada"
    situation = node.get("situacao") or ""
    if "cancelad" in normalize(situation):
        return "cancelada"
    return situation or ("sem revogação registrada" if node.get("revogada") is False else "situação não informada")


def references(text):
    """Citações de normas (com artigos) e de precedentes num texto livre, sem consultar o acervo.

    Cada artigo é atribuído à norma citada logo depois dele ("art. 413 do Código Civil") ou, na
    falta, logo antes ("Lei nº 13.709/2018, art. 48").
    """
    plain = normalize(text)
    plain = plain if len(plain) == len(text) else text.casefold()
    norms = []  # (início, fim, ref, texto)
    taken = []
    for m in CITATION.finditer(text):
        if (m["scope"] or "").lower() in ("estadual", "municipal", "distrital"):
            continue
        kind = next(k for k in ("lc", "ld", "dl", "dlg", "dec", "mp", "ec", "lei") if m[k])
        ref = (kind, number(m["num"]), full_year(m["yy"] or m["year"]))
        if ref[1]:
            norms.append((m.start(), m.end(), ref, m[0]))
            taken.append((m.start(), m.end()))
    for m in ALIAS.finditer(plain):
        if not any(a <= m.start() < b for a, b in taken):
            norms.append((m.start(), m.end(), ALIAS_REFS[m[1]], text[m.start():m.end()]))
            taken.append((m.start(), m.end()))
    articles = list(ARTICLE_REF.finditer(text))
    for m in SHORT_ALIAS.finditer(plain):
        near = any(0 <= m.start() - a.end() <= 12 for a in articles)
        if near and not any(a <= m.start() < b for a, b in taken):
            norms.append((m.start(), m.end(), ALIAS_REFS[m[1]], text[m.start():m.end()]))
    norms.sort()
    found = {}
    for start, _end, ref, label in norms:
        found.setdefault(ref, {"ref": ref, "text": label, "articles": [], "position": start})
    for a in articles:
        after = [n for n in norms if 0 <= n[0] - a.end() <= 70 and not any(a.end() < b.start() < n[0] for b in articles)
                 and not BREAK.search(text, a.end(), n[0])]
        before = [n for n in norms if 0 <= a.start() - n[1] <= 25]
        # "CPC/1973 Art. 300, Código Civil…": a norma colada antes do artigo vence a seguinte, salvo "do"/"da".
        tight = before and a.start() - before[-1][1] <= 3 and not CONNECTOR.match(text, a.end())
        target = before[-1] if tight else after[0] if after else before[-1] if before else None
        if not target:
            continue
        labels = []
        previous = None
        for part in ARTICLE_PART.finditer(a["list"]):
            value = int(part["num"].replace(".", ""))
            sep = (part["sep"] or "").lower()
            if previous is not None and sep in ("a", "ao", "até") and 0 < value - previous <= 20:
                labels.extend(article_label(n) for n in range(previous + 1, value + 1))
            else:
                labels.append(article_label(value, part["suffix"]))
            previous = value
        entry = found[target[2]]
        entry["articles"] = list(dict.fromkeys(entry["articles"] + labels))
    precedents = {}
    for m in PRECEDENT.finditer(text):
        kind, value = normalize(m["kind"]), int(m["num"].replace(".", ""))
        court = (m["court"] or "").upper() or None
        if kind == "tema" and not court:
            continue  # "tema 1" sem tribunal costuma não ser precedente
        if kind.startswith("sumula vinculante"):
            id, court = f"{PREFIX}jurisprudencia:stf:sumulas-vinculantes:sumula-vinculante-{value}", "STF"
        elif kind.startswith("sumula"):
            id = f"{PREFIX}jurisprudencia:{COURT_PATHS[court]}-{value}" if court in COURT_PATHS else None
        elif "repercussao" in kind or (kind.startswith("tema") and court == "STF"):
            id, court = f"{PREFIX}jurisprudencia:stf:repercussao-geral:tema-{value}", "STF"
        elif kind.startswith("tema"):
            id, court = f"{PREFIX}jurisprudencia:stj:repetitivos:tema-{value}", "STJ"
        else:
            id, court = f"{PREFIX}jurisprudencia:stf:controle-concentrado:{kind}-{value}", "STF"
        label = re.sub(r"\s+", " ", f"{m['kind']} {m['num']}" + (f" do {court}" if court else "")).strip()
        precedents.setdefault(id or label, {"id": id, "text": label, "court": court, "position": m.start()})
    return list(found.values()), list(precedents.values())


def verify(corpus, sections):
    """Confere no acervo as citações de cada seção: normas, artigos e precedentes.

    Devolve normas e precedentes resolvidos (com a seção onde aparecem) e alertas de fundamentos
    revogados, dispositivos inexistentes ou revogados e precedentes não localizados ou cancelados.
    """
    cited, precedents = {}, {}
    for section, text in sections.items():
        norms, found = references(text)
        for item in norms:
            entry = cited.setdefault(item["ref"], {"ref": item["ref"], "text": item["text"], "articles": {},
                                                   "sections": []})
            entry["sections"] = list(dict.fromkeys(entry["sections"] + [section]))
            for label in item["articles"]:
                entry["articles"].setdefault(label, section)
        for item in found:
            entry = precedents.setdefault(item["id"] or item["text"], {**item, "sections": []})
            entry["sections"] = list(dict.fromkeys(entry["sections"] + [section]))
    if not corpus:
        return {"norms": [], "precedents": [], "unresolved": [
            {"text": n["text"], "articles": list(n["articles"])} for n in cited.values()], "alerts": []}
    resolved = corpus.resolve(ref for ref in cited if ref[0] != "cf")
    resolved.update({ref: CF for ref in cited if ref[0] == "cf"})
    successors = {ref: formal(SUCCESSORS[ref[:2]][0]) for ref in cited if ref[:2] in SUCCESSORS}
    resolved.update({("succ",) + ref: id for ref, id in corpus.resolve(successors.values()).items()})
    ids = [id for ref, id in resolved.items() if ref[0] != "succ"]
    ids += [p["id"] for p in precedents.values() if p["id"]]
    nodes = {n["id"]: n for n in corpus.entities(ids + [id for ref, id in resolved.items() if ref[0] == "succ"])}
    changes = corpus.amendments([id for id in ids if not nodes.get(id, {}).get("revogada")])
    norms, alerts, unresolved = [], [], []
    for ref, entry in cited.items():
        id = resolved.get(ref)
        node = nodes.get(id)
        if not node:
            unresolved.append({"text": entry["text"], "articles": list(entry["articles"]),
                               "section": entry["sections"][0]})
            continue
        name = short(node)
        texts = corpus.articles(id)
        articles = []
        for label, section in entry["articles"].items():
            body = find_article(texts, label) if texts else None
            state = "não verificado" if not texts else "não localizado" if body is None else (
                "revogado" if re.search(r"revogad", (body or "")[:220], re.I) and len(clean(body, 400)) < 260
                else "alterado" if re.search(r"reda[çc][ãa]o\s+dada|inclu[íi]d[oa]\s+pel", body or "", re.I)
                else "localizado")
            articles.append({"label": label, "section": section, "state": state,
                             "text": clean(body, 600) if body else None})
            where = f"{name}, {label}"
            if state == "não localizado":
                alerts.append({"level": "alta", "kind": "artigo_inexistente", "norm": id, "section": section,
                               "title": f"{where}: dispositivo não encontrado no texto da norma",
                               "detail": f"O texto integral de {node['label']} no acervo não contém {label}. "
                                         "Confira se a citação está correta."})
            elif state == "revogado" and not node.get("revogada"):
                alerts.append({"level": "média", "kind": "dispositivo_revogado", "norm": id, "article": label,
                               "section": section, "title": f"{where}: dispositivo revogado",
                               "detail": clean(body, 220)})
        situation = status(node)
        item = {"id": id, "label": node["label"], "short": name, "tipo": node.get("tipo"), "status": situation,
                "revogada": bool(node.get("revogada")), "articles": articles, "sections": entry["sections"],
                "citation": entry["text"], "amendments": changes.get(id)}
        if node.get("revogada"):
            successor = None
            if ref[:2] in SUCCESSORS:
                citation, article = SUCCESSORS[ref[:2]]
                target = nodes.get(resolved.get(("succ",) + successors[ref]))
                if target:
                    successor = {"id": target["id"], "label": target["label"], "short": short(target),
                                 "article": article}
            item["successor"] = successor
            cited_articles = ", ".join(a["label"] for a in articles)
            alerts.append({"level": "alta", "kind": "norma_revogada", "norm": id, "section": entry["sections"][0],
                           "successor": successor,
                           "title": f"{name}{' (' + cited_articles + ')' if cited_articles else ''}: norma revogada",
                           "detail": (f"Substituída por {successor['short']} ({successor['label']}), "
                                      f"conforme {successor['article']}." if successor
                                      else "O acervo registra a norma como revogada.")})
        norms.append(item)
    found = []
    for _key, entry in precedents.items():
        node = nodes.get(entry["id"]) if entry["id"] else None
        if not node:
            alerts.append({"level": "alta" if entry["id"] else "média", "kind": "precedente_nao_localizado",
                           "section": entry["sections"][0],
                           "title": f"{entry['text']}: precedente não localizado no acervo",
                           "detail": "Não há precedente com esse número no acervo importado. Confira o número e o "
                                     "tribunal antes de usar a citação." if entry["id"] else
                                     "O tribunal não foi informado junto ao número; a citação não pôde ser conferida."})
            continue
        situation = status(node)
        text = corpus.articles(entry["id"])
        summary = statement(next(iter(text.values()), "") if text else "", node.get("ementa") or "")
        found.append({"id": node["id"], "label": node["label"], "tipo": node.get("tipo"), "court": entry["court"],
                      "status": situation, "text": summary, "sections": entry["sections"],
                      "citation": entry["text"]})
        if situation == "cancelada":
            alerts.append({"level": "alta", "kind": "precedente_cancelado", "norm": node["id"],
                           "section": entry["sections"][0], "title": f"{node['label']}: cancelada",
                           "detail": "O precedente consta como cancelado no acervo."})
    order = {"alta": 0, "média": 1, "info": 2}
    alerts.sort(key=lambda a: order[a["level"]])
    return {"norms": norms, "precedents": found, "unresolved": unresolved, "alerts": alerts}


def basis(corpus):
    """Dispositivos que fundamentam cada campo de regra, resolvidos uma vez por acervo aberto."""
    if not corpus:
        return {}
    cached = corpus.cache.get("basis")
    if cached is not None:
        return cached
    refs = {citation: formal(citation) for entries in BASIS.values() for citation, _, _ in entries}
    ids = corpus.resolve(refs.values())
    nodes = {n["id"]: n for n in corpus.entities(ids.values())}
    cached = {}
    for field, entries in BASIS.items():
        for citation, articles, summary in entries:
            node = nodes.get(ids.get(refs[citation]))
            if not node:
                continue
            texts = corpus.articles(node["id"])
            for label in articles:
                body = find_article(texts, label)
                cached.setdefault(field, []).append({
                    "norm": node["id"], "label": node["label"], "short": short(node), "article": label,
                    "summary": summary, "status": status(node), "text": clean(body, 900) if body else None})
    corpus.cache["basis"] = cached
    return cached


def link_basis(s):
    """Liga cada regra ao dispositivo legal que a fundamenta no grafo (idempotente)."""
    found = basis(s.corpus)
    linked = 0
    for rule in {r["key"]: r for r in s.all("rules")}.values():
        items = found.get(rule["field"], [])
        for norm in dict.fromkeys(i["norm"] for i in items):
            if s.get("entities", rule["key"]) and s.norm(norm):
                first = next(i["article"] for i in items if i["norm"] == norm)
                s.edge(rule["key"], norm, "RULE_BASED_ON_NORM", norm, first, method="base legal")
                linked += 1
    return linked


@lru_cache(maxsize=32)
def article_index(corpus, norm):
    """Índice BM25 dos artigos de uma norma (tokens por artigo, frequência de documentos)."""
    articles = [(label, text) for label, text in corpus.articles(norm).items() if label.startswith("Art.")]
    counts = [Counter(tokens(text)) for _, text in articles]
    df = Counter(term for c in counts for term in c)
    average = sum(sum(c.values()) for c in counts) / max(len(counts), 1)
    return [label for label, _ in articles], counts, df, average


def rank_articles(corpus, norm, terms, hints, base=()):
    """Artigos da norma por BM25 (mais o peso dos artigos indicados) e quantos termos da pergunta casam."""
    labels, counts, df, average = article_index(corpus, norm)
    total = len(labels)
    results = []
    for label, c in zip(labels, counts):
        size = sum(c.values())
        norm_len = 1.2 * (0.25 + 0.75 * size / max(average, 1))
        score = sum(log(1 + (total - df[t] + .5) / (df[t] + .5)) * 2.2 * c[t] / (c[t] + norm_len)
                    for t in terms if c[t])
        matched = sum(1 for t in base if c[t])
        hint = hints.get(label, 0)
        if score or hint:
            results.append((score + hint, matched, label))
    return sorted(results, reverse=True)


def question_terms(task, s, cited=""):
    """Termos de busca da pergunta, sem palavras vazias, nomes de partes e o texto das citações."""
    ignore = {t for n in s.all("entities") if n["type"] in ("Supplier", "Organization", "Person")
              for t in tokens(n["label"])} | set(tokens(cited))
    base = [t for t in tokens(task) if t not in STOP and t not in ignore and len(t) > 2 and not t.isdigit()]
    extra = [w for t in base for w in EXPAND.get(t, "").split()]
    return set(base), set(base) | set(extra)


# Arestas que declaram a norma aplicável ao próprio contrato (e não, por exemplo, citada num processo).
DECLARED = {"CONTRACT_SUBJECT_TO_NORM", "NORM_FULL_TEXT"}


def legal_sources(s, task, contract_id, network, limit=3):
    """Trechos de lei (`LEX-n`) para uma consulta, ordenados por BM25 sobre os artigos.

    Candidatos: normas e artigos citados na pergunta, fundamentos das regras do tema (com o caminho
    contrato → regra → norma) e normas declaradas no contrato, estas só por correspondência textual
    forte. Normas revogadas só entram quando citadas na pergunta.
    """
    corpus = s.corpus
    if not corpus or not task.strip():
        return []
    q = normalize(task)
    candidates = {}

    def add(norm, reason, articles=(), weight=0.0, via=None, strict=False):
        entry = candidates.setdefault(norm, {"general": [], "articles": {}, "strict": strict, "explicit": False})
        entry["strict"] = entry["strict"] and strict
        if not articles and reason not in entry["general"]:
            entry["general"].append(reason)
        for label in articles:
            weight_, reasons, via_ = entry["articles"].get(label, (0, [], None))
            entry["articles"][label] = (max(weight_, weight), list(dict.fromkeys(reasons + [reason])), via_ or via)
        return entry

    norms, _ = references(task)
    resolved = corpus.resolve(n["ref"] for n in norms if n["ref"][0] != "cf")
    for n in norms:
        id = CF if n["ref"][0] == "cf" else resolved.get(n["ref"])
        if id:
            entry = add(id, "Norma citada na pergunta", n["articles"], 20)
            entry["explicit"] = True
            if not n["articles"]:
                entry["general"].append("Norma citada na pergunta")
    fields = {f for f, terms in FIELD_TERMS.items() if any(t in q for t in terms)}
    if any(t in q for t in PRIVACY):
        fields |= {"annex", "incident", "security"}
    rules = {r["field"]: r for r in live_rules(s)}
    found = basis(corpus)
    for field in sorted(fields):
        for item in found.get(field, []) if field in rules else ():
            add(item["norm"], f"Fundamento legal da regra {rules[field]['name']}", [item["article"]], 10,
                rules[field]["key"])
    edges = {e["id"]: e["type"] for e in network["edges"]}
    for id, path in network["paths"].items():
        if id.startswith(PREFIX) and not norms and path and all(edges.get(e) in DECLARED for e in path):
            add(id, "Norma declarada no contrato", strict=True)
    if not candidates:
        return []
    base, terms = question_terms(task, s, " ".join(n["text"] for n in norms))
    # Correspondência textual numa norma inteira só conta se cobrir a maior parte da pergunta.
    need = max(2, ceil(.6 * len(base)))
    litigation = any(t in q + " " for t in PROCESS_TERMS)
    nodes = {n["id"]: n for n in corpus.entities(candidates)}
    scored = []
    for norm, entry in candidates.items():
        node = nodes.get(norm)
        if not node:
            continue
        hints = {label: weight for label, (weight, _, _) in entry["articles"].items()}
        textual = 0  # além dos artigos indicados, no máximo um por correspondência textual
        for score, matched, label in rank_articles(corpus, norm, terms, hints, base):
            if label in hints:
                weight, reasons, via = entry["articles"][label]
                scored.append((score, norm, label, reasons + entry["general"], via))
                continue
            if textual or (node.get("revogada") and not entry["explicit"]) or (entry["explicit"] and hints):
                continue
            if entry["strict"] and (litigation or matched < need or score < 4):
                continue
            textual += 1
            scored.append((score, norm, label, entry["general"] + ["Correspondência textual com a pergunta"], None))
        for label, (weight, reasons, via) in entry["articles"].items():
            if label not in {item[2] for item in scored if item[1] == norm}:
                # Artigo citado que o texto do acervo não contém: a ausência também é informação.
                scored.append((weight, norm, label, reasons + ["Dispositivo não localizado no texto do acervo"], via))
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    sources = []
    for i, (score, norm, label, reasons, via) in enumerate(scored[:limit], 1):
        node = nodes[norm]
        text = find_article(corpus.articles(norm), label)
        body = clean(text, 2600) if text else f"{label} não consta do texto integral desta norma no acervo."
        sources.append({"id": f"LEX-{i}", "title": f"{short(node)} · {label}",
                        "status": "norma do acervo · " + status(node),
                        "content": f"{node['label']} · {label}\n{body}", "ref": {"id": norm, "section": label},
                        "node": norm, **({"via": via} if via else {}),
                        "selection_reasons": list(dict.fromkeys(reasons)), "score": round(score, 3)})
    return sources


PROCESS_TERMS = ("processo", "acao judicial", "litigio", "judicial", "contestacao", "peticao", "sentenca",
                 "tribunal", "cnj", "reu ", "autora", "demanda")


def process_sources(s, task, contract_id, network, limit=2, actor=None):
    """Processos anexados ligados ao contrato ou ao fornecedor, quando a pergunta trata de litígios. Com `actor`,
    salas que o ator não vê (fora da equipe e sem `process:all`) ficam de fora."""
    q = normalize(task) + " "
    if not any(t in q for t in PROCESS_TERMS):
        return []
    contract = s.get("contracts", contract_id)
    picked = []
    for p in s.all("processes"):
        if actor is not None and actor not in p.get("members", []) and "process:all" not in permissions.permissions(actor):
            continue
        if contract_id in p.get("contracts", []) or contract["supplier"] in p.get("suppliers", []):
            picked.append(p)
    sources = []
    for p in picked[:limit]:
        doc = s.get("documents", p["document"])
        if not doc:
            continue
        facts = summary_text(p)
        reason = ("Processo anexado relacionado ao contrato" if contract_id in p.get("contracts", [])
                  else "Processo anexado em que o fornecedor é parte")
        sources.append({"id": doc["id"], "title": doc["title"], "status": "processo judicial anexado",
                        "content": facts + "\n\n" + doc["content"],
                        "selection_reasons": [reason, "A pergunta trata de processos ou litígios"]})
    return sources


def summary_text(p):
    parts = [f"Processo {p.get('number') or 'sem número CNJ'}", p.get("classe")]
    lines = [" · ".join(x for x in parts if x)]
    for party in p.get("parties", []):
        lines.append(f"{party['side']}: {party['name']}")
    if p.get("value"):
        lines.append(f"Valor da causa: {p['value']['text']}")
    for alert in p.get("alerts", [])[:6]:
        lines.append(f"Alerta ({alert['level']}): {alert['title']}")
    return "\n".join(lines)


def listing(items):
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} e {items[-1]}"


def room_visible(record, actor):
    """Sala que o ator pode ver: está na equipe ou tem `process:all`. Sem ator (uso interno), tudo é visível."""
    return actor is None or actor in record.get("members", []) or "process:all" in permissions.permissions(actor)


def contract_legal(s, contract, actor=None):
    """Base legal por regra e alertas jurídicos do contrato (litígios e normas citadas). Com `actor`, salas fora da
    equipe não aparecem nem como litígio nem como alerta: número, classe e valor da causa são dados da sala."""
    corpus = s.corpus
    found = basis(corpus)
    rules = {r["key"]: r for r in live_rules(s)}
    result = {key: found.get(rule["field"], []) for key, rule in rules.items()}
    alerts = []
    version = s.get("contract_versions", contract["current"])
    cited = [e["target"] for e in s.all("relationships")
             if e["type"] == "DOCUMENT_CITES_NORM" and e["source"] == version["document"]]
    for node in corpus.entities(cited) if corpus and cited else ():
        if node.get("revogada"):
            alerts.append({"level": "alta", "kind": "norma_revogada", "norm": node["id"],
                           "title": f"O contrato cita {node['label']}, revogada",
                           "detail": "Atualize a referência normativa da cláusula."})
    processes = []
    for p in s.all("processes"):
        direct = contract["id"] in p.get("contracts", [])
        party = contract["supplier"] in p.get("suppliers", [])
        if not (direct or party) or not room_visible(p, actor):
            continue
        processes.append({k: p.get(k) for k in ("id", "number", "classe", "piece", "value", "court", "document")})
        label = p.get("number") or p["id"]
        explicit = any(link["id"] == contract["id"] and link["method"] == "menção explícita"
                       for link in p.get("contract_links", []))
        alerts.append({"level": "alta" if explicit else "média", "kind": "litigio", "process": p["id"],
                       "title": f"{contract['supplier']} é parte no processo {label}",
                       "detail": " · ".join(x for x in (p.get("classe"), p.get("value", {}) and p["value"]["text"],
                                                         f"{len(p.get('alerts', []))} alertas de citação") if x)})
        discussed = {(n["id"], a["label"]) for n in p.get("norms", []) for a in n["articles"]}
        for key, items in result.items():
            shared = [i for i in items if (i["norm"], i["article"]) in discussed]
            if shared:
                grouped = {}
                for i in shared:
                    grouped.setdefault(i["short"], []).append(i["article"].removeprefix("Art. "))
                names = "; ".join(f"{name}, {'arts.' if len(n) > 1 else 'art.'} {listing(n)}" for name, n in grouped.items())
                alerts.append({"level": "média", "kind": "litigio_fundamento", "process": p["id"], "rule": key,
                               "title": f"O processo {label} discute o fundamento da regra {rules[key]['name']}",
                               "detail": f"A peça cita os mesmos dispositivos ({names}). "
                                         "Considere o entendimento do caso nesta revisão."})
    return {"available": bool(corpus), "basis": result, "alerts": alerts, "processes": processes}


def warm(corpus):
    """Pré-carrega fundamentos e índices de artigos para a primeira consulta não pagar a leitura."""
    try:
        for items in basis(corpus).values():
            for item in items:
                article_index(corpus, item["norm"])
    except Exception:
        pass
