"""Acervo normativo do repositório ctresb/leis, indexado em DuckDB.

O banco é construído por `python -m backend.app.corpus_build` a partir dos arquivos Markdown
em `data/leis/`. A aplicação o abre somente para leitura: metadados, arestas entre normas e
índice de busca ficam no DuckDB; o texto integral é lido do arquivo de origem sob demanda.
"""
import json
import os
import re
import threading
from collections import OrderedDict
from datetime import date
from pathlib import Path

from .store import ROOT, normalize

DEFAULT_DB = ROOT / "data/leis.duckdb"
DEFAULT_SOURCE = ROOT / "data/leis"
PREFIX = "lex:"
FEDERAL = "BR"
RELATIONS = {
    "NORM_CITES_NORM": ("LegalNorm", "LegalNorm"),
    "NORM_AMENDS_NORM": ("LegalNorm", "LegalNorm"),
    "NORM_REVOKES_NORM": ("LegalNorm", "LegalNorm"),
}
# Prioridade de exibição quando uma norma tem mais vizinhos do que o limite pedido.
RANK = {"NORM_REVOKES_NORM": 0, "NORM_AMENDS_NORM": 1, "NORM_CITES_NORM": 2}

# Vocabulário canônico do campo `tipo` (scripts/comum.py do acervo) reduzido às espécies
# que o texto de outras normas cita por número.
KIND_BY_TYPE = {
    "lei ordinaria": "lei", "lei": "lei", "lei promulgada": "lei",
    "lei complementar": "lc", "lei delegada": "ld", "decreto-lei": "dl", "decreto": "dec",
    "decreto legislativo": "dlg", "medida provisoria": "mp", "emenda constitucional": "ec",
    "constituicao estadual": "ce", "constituicao federal": "cf",
}
ESFERA = {"federal": "federal", "estaduais": "estadual", "municipais": "municipal",
          "reguladores": "regulador", "jurisprudencia": "jurisprudencia", "tratados": "tratado"}

HEADER = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
ARTICLE = re.compile(r"^[ \t>*_#]*Art(?:igo)?\.?[ \t]*(\d{1,4}(?:\.\d{3})*)[ \t]*([º°ªo])?(?:[ \t]*-[ \t]*([A-Z]{1,2})\b)?",
                     re.M | re.I)
_KINDS = [
    ("lc", r"lei\s+complementar"), ("ld", r"lei\s+delegada"), ("dl", r"decreto[\s-]*lei"),
    ("dlg", r"decreto\s+legislativo"), ("dec", r"decreto"), ("mp", r"medida\s+provis[óo]ria"),
    ("ec", r"emenda\s+constitucional"), ("lei", r"lei(?:\s+ordin[áa]ria)?"),
]
CITATION = re.compile(
    r"\b(?:" + "|".join(f"(?P<{key}>{pattern})" for key, pattern in _KINDS) + r")"
    r"(?:\s+(?P<scope>federal|estadual|distrital|municipal))?"
    r"\s*(?:n(?:[º°o]|\.|[úu]mero)?\.?\s*)?"
    r"(?P<num>\d{1,3}(?:\.\d{3})+|\d+)(?:-[A-Z0-9]{1,2})?(?![\d.,]\d)"
    r"(?:\s*/\s*(?P<yy>\d{4}|\d{2})(?!\d)"
    r"|,?\s+de\s+(?:\d{1,2}\s*[º°o]?\s+de\s+[a-zç]+\s+de\s+|\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*)"
    r"(?P<year>\d{4}|\d{2})(?!\d))?",
    re.I)
CONSTITUTION = re.compile(
    r"\bConstitui[çc][ãa]o\s+(?:(?P<cf>Federal|da\s+Rep[úu]blica)|(?P<ce>Estadual|do\s+Estado))"
    r"(?:\s+de\s+(?P<cy>\d{4}))?", re.I)
_TAIL = r"\s*(?:[ao]s?\s+)?(?:(?:§|art|inc|al[íi]n|par[áa]g|cap)[^;()]{0,80}?\s+d[ao]s?\s+)?$"
AMENDED_BY = re.compile(r"(?:reda[çc][ãa]o\s+dada|inclu[íi]d[oa]s?|acrescid[oa]s?|acrescentad[oa]s?|alterad[oa]s?"
                        r"|renumerad[oa]s?|modificad[oa]s?)\s+(?:pel[oa]s?|por)" + _TAIL
                        + r"|convertid[oa]s?\s+(?:n[ao]s?|em)" + _TAIL, re.I)
REVOKED_BY = re.compile(r"revogad[oa]s?\s+(?:pel[oa]s?|por)" + _TAIL, re.I)
REVOKES = re.compile(r"(?:revoga(?:m)?(?:-se)?|ficam?\s+revogad[oa]s?)" + _TAIL, re.I)
AMENDS = re.compile(r"(?:altera(?:m)?(?:-se)?|d[áa]\s+nova\s+reda[çc][ãa]o)" + _TAIL, re.I)
NUMBER_DOTS = re.compile(r"(?<=\d)\.(?=\d{3}\b)")
MAX_CITATIONS = 5000
# Nomes populares que a ementa oficial não traz. Cada apelido aponta para a citação formal.
ALIASES = {
    ("cdc", "codigo de defesa do consumidor"): "Lei nº 8.078/1990",
    ("clt", "consolidacao das leis do trabalho"): "Decreto-Lei nº 5.452/1943",
    ("codigo civil",): "Lei nº 10.406/2002",
    ("cpc", "codigo de processo civil"): "Lei nº 13.105/2015",
    ("codigo penal",): "Decreto-Lei nº 2.848/1940",
    ("cpp", "codigo de processo penal"): "Decreto-Lei nº 3.689/1941",
    ("ctn", "codigo tributario nacional"): "Lei nº 5.172/1966",
    ("eca", "estatuto da crianca e do adolescente"): "Lei nº 8.069/1990",
    ("lgpd", "lei geral de protecao de dados"): "Lei nº 13.709/2018",
    ("marco civil da internet", "marco civil"): "Lei nº 12.965/2014",
    ("lei de licitacoes", "nova lei de licitacoes"): "Lei nº 14.133/2021",
    ("lrf", "lei de responsabilidade fiscal"): "Lei Complementar nº 101/2000",
    ("lei anticorrupcao", "lei da empresa limpa"): "Lei nº 12.846/2013",
    ("lai", "lei de acesso a informacao"): "Lei nº 12.527/2011",
    ("lei de improbidade administrativa", "lei de improbidade"): "Lei nº 8.429/1992",
    ("lei do inquilinato",): "Lei nº 8.245/1991",
    ("lei de falencias", "lei de recuperacao judicial"): "Lei nº 11.101/2005",
    ("constituicao federal", "constituicao da republica", "cf/88", "cf 88"): "Constituição Federal",
}


def norm_id(relative):
    """`federal/leis-ordinarias/2018/lei-13709-2018-08-14.md` → `lex:federal:leis-ordinarias:2018:lei-13709-2018-08-14`."""
    return PREFIX + relative.replace("\\", "/").removesuffix(".md").replace("/", ":")


def norm_path(id):
    return id.removeprefix(PREFIX).replace(":", "/") + ".md"


def scalar(value):
    value = value.strip()
    if value[:1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value.strip('"')
    if value[:1] == "'":
        return value[1:-1].replace("''", "'")
    if value in ("", "null", "~"):
        return None
    if value in ("true", "false"):
        return value == "true"
    return value


def parse(text):
    """Separa o cabeçalho YAML plano usado pelo acervo e o corpo da norma."""
    match = HEADER.match(text)
    if not match:
        return {}, text
    meta = {}
    for line in match[1].splitlines():
        key, sep, value = line.partition(":")
        if sep and key and key[0] not in " \t#-":
            meta[key.strip()] = scalar(value)
    return meta, text[match.end():]


def number(value):
    digits = re.match(r"\s*(\d[\d.]*)", str(value or ""))
    return int(digits[1].replace(".", "")) if digits else None


def full_year(value, today=date.today().year):
    if not value:
        return None
    year = int(value)
    if year < 100:
        year += 2000 if year <= today % 100 else 1900
    return year


def outline(body):
    """Lista (posição, rótulo) dos artigos. Rótulos repetidos recebem sufixo, como nas seções."""
    marks, seen = [], {}
    for m in ARTICLE.finditer(body):
        label = f"Art. {m[1]}{'º' if m[2] else ''}{'-' + m[3].upper() if m[3] else ''}"
        seen[label] = seen.get(label, 0) + 1
        marks.append((m.start(), label if seen[label] == 1 else f"{label} ({seen[label]})"))
    return marks


def sections(body, marks=None):
    marks = outline(body) if marks is None else marks
    if not marks:
        return {"Texto": body.strip()}
    result = {}
    if body[:marks[0][0]].strip():
        result["Preâmbulo"] = body[:marks[0][0]].strip()
    for i, (start, label) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(body)
        result[label] = body[start:end].strip()
    return result


def article_at(marks, position):
    """Chave de `sections()` onde está a posição."""
    label = "Preâmbulo" if marks else "Texto"
    for start, name in marks:
        if start > position:
            break
        label = name
    return label


def citations(body, marks=None):
    """Extrai referências a normas: espécie, escopo, número, ano, relação e artigo de origem.

    A relação é inferida pelo texto imediatamente anterior: `redação dada pela Lei X` indica que
    X alterou a norma lida; `revoga a Lei X` indica que a norma lida revogou X.
    """
    marks = outline(body) if marks is None else marks
    found = {}
    for m in CITATION.finditer(body):
        kind = next(key for key, _ in _KINDS if m[key])
        before = body[max(0, m.start() - 90):m.start()]
        rel = ("amended_by" if AMENDED_BY.search(before) else "revoked_by" if REVOKED_BY.search(before)
               else "revokes" if REVOKES.search(before) else "amends" if AMENDS.search(before) else "cites")
        scope = (m["scope"] or "").lower().replace("distrital", "estadual") or None
        key = (kind, scope, number(m["num"]), full_year(m["yy"] or m["year"]), rel)
        if key in found:
            found[key][1] += 1
        elif len(found) < MAX_CITATIONS:
            found[key] = [article_at(marks, m.start()), 1]
    for m in CONSTITUTION.finditer(body):
        if m["cy"] and (m["ce"] or m["cy"] != "1988"):
            continue
        key = ("cf" if m["cf"] else "ce", None, 0, None, "cites")
        if key in found:
            found[key][1] += 1
        elif len(found) < MAX_CITATIONS:
            found[key] = [article_at(marks, m.start()), 1]
    return [(*key, article, count) for key, (article, count) in found.items()]


def describe(relative, meta, body):
    """Linha da tabela `norms` para um arquivo do acervo."""
    relative = relative.replace("\\", "/")
    parts = relative.split("/")
    if relative == "constituicao.md":
        meta = {"titulo": "Constituição da República Federativa do Brasil de 1988", "tipo": "Constituição Federal",
                "numero": "", "data": "1988-10-05", "situacao": "Em vigor", "revogada": False,
                "fonte": "https://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm", **meta}
        esfera = "constituicao"
    else:
        esfera = ESFERA.get(parts[0], parts[0])
    uf = meta.get("uf") or (parts[1] if esfera in ("estadual", "municipal") and len(parts) > 2 else None)
    if esfera == "estadual":
        juris = uf
    elif esfera == "municipal":
        juris = f"{uf}/{parts[2]}" if len(parts) > 3 else uf
    else:
        juris = FEDERAL
    tipo = str(meta.get("tipo") or "")
    kind = KIND_BY_TYPE.get(normalize(tipo).strip())
    if kind in ("cf", "ce") and esfera not in ("constituicao", "estadual"):
        kind = None
    raw_date = str(meta.get("data") or "")
    when = raw_date[:10] if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", raw_date) else None
    year = int(when[:4]) if when else number(meta.get("ano"))
    title = str(meta.get("titulo") or parts[-1].removesuffix(".md"))
    place = {"estadual": uf, "municipal": f"{meta.get('municipio') or parts[2]}/{uf}" if len(parts) > 3 else uf,
             "regulador": parts[1].upper() if len(parts) > 2 else None,
             "jurisprudencia": str(meta.get("tribunal") or (parts[1].upper() if len(parts) > 2 else ""))}.get(esfera)
    ementa = re.sub(r"\s+", " ", str(meta.get("ementa") or "")).strip()
    revoked = meta.get("revogada")
    return {
        "id": norm_id(relative), "path": relative, "titulo": title, "label": f"{title} · {place}" if place else title,
        "tipo": tipo or None, "kind": kind, "numero": str(meta.get("numero") or "") or None,
        "num": 0 if kind in ("cf", "ce") else number(meta.get("numero")), "data": when, "ano": year,
        "esfera": esfera, "juris": juris, "uf": uf, "municipio": meta.get("municipio"),
        "orgao": meta.get("orgao"), "tribunal": meta.get("tribunal"), "ementa": ementa[:2000] or None,
        "situacao": meta.get("situacao") or None, "revogada": revoked if isinstance(revoked, bool) else None,
        "urn": meta.get("urn"), "fonte": meta.get("fonte"), "chars": len(body),
        "busca": NUMBER_DOTS.sub("", normalize(f"{title} {meta.get('numero') or ''} {tipo} {ementa[:600]} {place or ''}")),
    }


def literals(ids):
    """Lista SQL de literais. Com parâmetros, o DuckDB não usa índice nem zone maps no IN (~20x mais lento)."""
    return ", ".join("'" + str(id).replace("'", "''") + "'" for id in ids)


def search_text(query):
    return NUMBER_DOTS.sub("", normalize(query))


class Corpus:
    """Leitura do acervo. Sem banco construído (ou sem duckdb instalado), fica indisponível."""

    def __init__(self, path=None, source=None):
        self.path = Path(path) if path else None
        self.source = Path(source) if source else DEFAULT_SOURCE
        self._con = None
        self._fts = False
        self._lock = threading.Lock()
        self._articles = OrderedDict()
        self._articles_lock = threading.Lock()
        # Resultados derivados e estáveis enquanto o banco estiver aberto (ex.: fundamentos das regras).
        self.cache = {}

    @classmethod
    def default(cls):
        if os.getenv("LEXGRAPH_CORPUS") == "":
            return cls(None)
        return cls(os.getenv("LEXGRAPH_CORPUS") or DEFAULT_DB, os.getenv("LEXGRAPH_LEIS") or DEFAULT_SOURCE)

    @property
    def available(self):
        return bool(self.path and self.path.is_file() and self._connection())

    def _connection(self):
        if self._con is None and self.path and self.path.is_file():
            with self._lock:
                if self._con is None:
                    try:
                        import duckdb
                        con = duckdb.connect(str(self.path), read_only=True)
                    except Exception:
                        self.path = None
                        return None
                    try:
                        con.execute("LOAD fts")
                        con.execute("SELECT fts_main_norms.match_bm25('lex:constituicao', 'lei')")
                        self._fts = True
                    except Exception:
                        self._fts = False
                    self._con = con
        return self._con

    def close(self):
        if self._con is not None:
            self._con.close()
            self._con = None
        self.cache.clear()
        self._articles.clear()

    def _rows(self, sql, params=()):
        con = self._connection()
        if con is None:
            return []
        cursor = con.cursor()
        try:
            result = cursor.execute(sql, params)
            names = [c[0] for c in result.description]
            return [dict(zip(names, row)) for row in result.fetchall()]
        finally:
            cursor.close()

    NODE_COLUMNS = ("id, label, titulo, tipo, kind, num, esfera, juris, uf, municipio, orgao, tribunal, data, "
                    "ementa, situacao, revogada, urn, fonte, in_degree, out_degree")

    @staticmethod
    def entity(row):
        when = row.get("data")
        return {**{k: v for k, v in row.items() if v is not None},
                "data": when.isoformat() if hasattr(when, "isoformat") else when,
                "type": "LegalNorm", "document": row["id"], "corpus": True}

    def get(self, id):
        if not str(id).startswith(PREFIX):
            return None
        rows = self._rows(f"SELECT {self.NODE_COLUMNS} FROM norms WHERE id = ?", [id])
        return self.entity(rows[0]) if rows else None

    def entities(self, ids):
        ids = [i for i in dict.fromkeys(ids) if str(i).startswith(PREFIX)]
        if not ids:
            return []
        rows = self._rows(f"SELECT {self.NODE_COLUMNS} FROM norms WHERE id IN ({literals(ids)})")
        return [self.entity(r) for r in rows]

    def neighbors(self, ids, limit=40, relation=None, current=False):
        """Arestas das normas pedidas, nos dois sentidos, até `limit` por norma, e o total de cada uma."""
        ids = [i for i in dict.fromkeys(ids) if str(i).startswith(PREFIX)]
        if not ids or (relation and relation not in RELATIONS):
            return [], {}
        where = f"AND type = '{relation}'" if relation else ""
        alive = "AND coalesce(o.revogada, false) = false" if current else ""
        params = [limit]
        rows = self._rows(f"""
            WITH e AS (
                SELECT source AS node, target AS other, source, target, type, n, doc, article
                FROM edges WHERE source IN ({literals(ids)}) {where}
                UNION ALL
                SELECT target AS node, source AS other, source, target, type, n, doc, article
                FROM edges WHERE target IN ({literals(ids)}) {where}
            ), r AS (
                SELECT e.*, count(*) OVER (PARTITION BY node) AS total,
                       row_number() OVER (PARTITION BY node ORDER BY
                           CASE type WHEN 'NORM_REVOKES_NORM' THEN 0 WHEN 'NORM_AMENDS_NORM' THEN 1 ELSE 2 END,
                           n DESC, o.data DESC NULLS LAST, other) AS rank
                FROM e JOIN norms o ON o.id = e.other
                WHERE true {alive}
            )
            SELECT * FROM r WHERE rank <= ? ORDER BY node, rank""", params)
        totals = {}
        edges = {}
        for r in rows:
            totals[r["node"]] = r["total"]
            id = f"{r['source']}/{r['type']}/{r['target']}"
            edges.setdefault(id, {"id": id, "source": r["source"], "target": r["target"], "type": r["type"],
                                  "document": r["doc"], "section": r["article"], "count": r["n"],
                                  "method": "extração do acervo", "start": None, "end": None})
        return list(edges.values()), totals

    def search(self, query, limit=20, esfera=None):
        text = search_text(query).strip()
        if not text or self._connection() is None:
            return []
        numbers = [int(t) for t in re.findall(r"\b\d+\b", text)]
        boost = """(CASE WHEN esfera IN ('constituicao', 'federal') THEN 2.0 WHEN esfera = 'estadual' THEN 1.2 ELSE 1.0 END)
                   * (CASE WHEN coalesce(revogada, false) THEN 0.6 ELSE 1.0 END)
                   * (CASE WHEN num IN (SELECT unnest(?::BIGINT[])) THEN 3.0 ELSE 1.0 END)
                   * (1 + ln(1 + coalesce(in_degree, 0)) / 4)"""
        filter = "AND esfera = ?" if esfera else ""
        extra = [esfera] if esfera else []
        if self._fts:
            rows = self._rows(f"""
                SELECT {self.NODE_COLUMNS}, score * {boost} AS score FROM (
                    SELECT *, fts_main_norms.match_bm25(id, ?) AS score FROM norms
                ) WHERE score IS NOT NULL {filter} ORDER BY score DESC, id LIMIT ?""", [numbers, text, *extra, limit])
        else:
            terms = [t for t in text.split() if len(t) > 1][:6] or [text]
            likes = " AND ".join("busca LIKE ?" for _ in terms)
            rows = self._rows(f"""
                SELECT {self.NODE_COLUMNS}, {boost} AS score FROM norms
                WHERE {likes} {filter} ORDER BY score DESC, data DESC NULLS LAST, id LIMIT ?""",
                [numbers, *[f"%{t}%" for t in terms], *extra, limit])
        found = [{**self.entity({k: v for k, v in r.items() if k != "score"}), "score": round(r["score"], 4)}
                 for r in rows]
        plain = normalize(query)
        aliased = [id for names, citation in ALIASES.items()
                   if any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", plain) for n in names)
                   for id in self.find(citation)]
        if not aliased:
            return found
        top = {n["id"]: {**n, "score": None} for n in self.entities(aliased)
               if not esfera or n.get("esfera") == esfera}
        return ([top[id] for id in dict.fromkeys(aliased) if id in top]
                + [n for n in found if n["id"] not in top])[:limit]

    @staticmethod
    def refs(text):
        """Citações federais de um texto livre como (espécie, número, ano), na ordem em que aparecem."""
        return list(dict.fromkeys((kind, num, year) for kind, scope, num, year, *_ in citations(text or "")
                                  if scope not in ("estadual", "municipal") and kind != "ce"))

    def resolve(self, refs):
        """Mapeia cada (espécie, número, ano) à norma federal mais recente que corresponda, numa só consulta.

        Uma consulta por citação custava ~140 ms no acervo completo; o lote com literais leva ~10 ms.
        """
        refs = list(dict.fromkeys((str(k), int(n), int(y) if y else None) for k, n, y in refs
                                  if k and n is not None))
        if not refs or self._connection() is None:
            return {}
        values = ", ".join(f"({i}, {literals([k])}, {n}, {y if y else 'CAST(NULL AS INTEGER)'})"
                           for i, (k, n, y) in enumerate(refs))
        rows = self._rows(f"""
            WITH q(i, kind, num, ano) AS (VALUES {values})
            SELECT q.i, n.id FROM q JOIN norms n
              ON n.kind = q.kind AND n.num = q.num AND n.juris = '{FEDERAL}' AND (q.ano IS NULL OR n.ano = q.ano)
            QUALIFY row_number() OVER (PARTITION BY q.i ORDER BY n.data DESC NULLS LAST, n.id) = 1""")
        return {refs[r["i"]]: r["id"] for r in rows}

    def find(self, text):
        """Normas federais citadas num texto livre (documentos da demonstração e uploads)."""
        if not text or self._connection() is None:
            return []
        refs = self.refs(text)
        found = self.resolve(refs)
        return list(dict.fromkeys(found[r] for r in refs if r in found))

    def articles(self, id):
        """Texto integral da norma dividido por artigo, com cache LRU (o Código Civil tem ~650 KB)."""
        if not str(id).startswith(PREFIX):
            return {}
        with self._articles_lock:
            if id in self._articles:
                self._articles.move_to_end(id)
                return self._articles[id]
        try:
            _, body = parse((self.source / norm_path(id)).read_text(encoding="utf-8"))
        except OSError:
            body = ""
        value = sections(body) if body.strip() else {}
        with self._articles_lock:
            self._articles[id] = value
            while len(self._articles) > 48:
                self._articles.popitem(last=False)
        return value

    def amendments(self, ids):
        """Para cada norma: quantas normas a alteraram e a alteração mais recente registrada no acervo.

        Só conta alterações federais ou da mesma jurisdição: atos de outras esferas que "alteram" uma lei
        federal são, em geral, falsos positivos da extração por texto.
        """
        ids = [i for i in dict.fromkeys(ids) if str(i).startswith(PREFIX)]
        if not ids:
            return {}
        rows = self._rows(f"""
            SELECT e.target AS id, count(*) AS total, max(s.data) AS data,
                   arg_max(s.id, s.data) AS last, arg_max(s.label, s.data) AS label
            FROM edges e JOIN norms s ON s.id = e.source JOIN norms t ON t.id = e.target
            WHERE e.type = 'NORM_AMENDS_NORM' AND e.target IN ({literals(ids)})
              AND (s.esfera IN ('federal', 'constituicao') OR (s.esfera = t.esfera AND s.juris = t.juris))
            GROUP BY e.target""")
        return {r["id"]: {"total": r["total"], "last": r["last"], "label": r["label"],
                          "data": r["data"].isoformat() if hasattr(r["data"], "isoformat") else r["data"]}
                for r in rows}

    def document(self, id):
        """Norma no formato de documento da API, com o texto lido do arquivo e seções por artigo."""
        node = self.get(id)
        if not node:
            return None
        file = self.source / norm_path(id)
        try:
            meta, body = parse(file.read_text(encoding="utf-8"))
        except OSError:
            meta, body = {}, ""
        content = body.strip() or node.get("ementa") or "Texto integral indisponível neste ambiente."
        return {"id": id, "title": node["label"], "source": "law", "type": node.get("tipo") or "Norma",
                "author": node.get("orgao") or node.get("tribunal") or "", "date": node.get("data"),
                "start": node.get("data"), "end": None,
                "status": "revogada" if node.get("revogada") else node.get("situacao")
                or ("sem revogação registrada" if node.get("revogada") is False else "situação não informada"),
                "version": 1, "authority": 4, "content": content,
                "sections": sections(body) if body.strip() else {"Ementa": content},
                "metadata": {"classification": "acervo", "path": norm_path(id), **{k: v for k, v in meta.items()
                             if isinstance(v, (str, int, bool)) and k not in ("titulo",)}},
                "official": node.get("fonte"), "ementa": node.get("ementa"),
                "relationships": [], "history": []}

    def stats(self):
        if self._connection() is None:
            return {"available": False}
        norms = self._rows("SELECT esfera, count(*) AS n FROM norms GROUP BY esfera ORDER BY n DESC")
        edges = self._rows("SELECT type, count(*) AS n FROM edges GROUP BY type ORDER BY n DESC")
        info = self._rows("SELECT key, value FROM info")
        return {"available": True, "search": "bm25" if self._fts else "substring",
                "norms": sum(r["n"] for r in norms), "by_esfera": {r["esfera"]: r["n"] for r in norms},
                "edges": sum(r["n"] for r in edges), "by_type": {r["type"]: r["n"] for r in edges},
                **{r["key"]: r["value"] for r in info}}
