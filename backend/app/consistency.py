"""Consistência dos argumentos de um processo judicial, em três camadas.

1. Argumentos e premissas extraídos da peça pela NeuraLake, em JSON validado contra as seções reais.
2. Premissas comparadas às fontes documentais pelo Jev (somente com `LEXGRAPH_JEV=1`).
3. Verificações de consistência interna feitas pelo código, sem IA: valor da causa, cálculo da multa,
   datas, CNPJ, pedidos sem fundamento, artigos e precedentes conferidos no acervo.
"""
import json
import re
from datetime import date as calendar_date

from . import governance, jev
from .generation import chat
from .legal import references
from .processes import LONG_DATE, MONTHS, NUMERIC_DATE, money
from .store import normalize

VERDICTS = ("compatível", "contraditório", "sem evidência")
SIDES = {"acusação": "Polo ativo", "defesa": "Polo passivo"}
MAX_ARGUMENTS = 14
MAX_PER_SIDE = 7
MAX_PREMISES = 6
MAX_SOURCES = 20
LOW_CONFIDENCE = 0.6
PENALTY = re.compile(r"multa[^.;\n%]{0,120}?(\d{1,3}(?:,\d{1,2})?)\s*%", re.I)
CONTRACT_VALUE = re.compile(r"valor\s+(?:total\s+|global\s+)?do\s+contrato[^R\n]{0,60}R\$\s*"
                            r"(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)", re.I)
CITES = re.compile(r"\bart\.|\bartigos?\b|\bs[úu]mula|\btema\b|\bc[óo]digo\b|\blei\b|\bdecreto\b|\bCPC\b", re.I)
ALERT_CHECKS = {"norma_revogada": "Validade dos artigos jurídicos", "artigo_inexistente": "Validade dos artigos jurídicos",
                "dispositivo_revogado": "Validade dos artigos jurídicos", "precedente_nao_localizado": "Precedentes",
                "precedente_cancelado": "Precedentes"}
EXTRACT_FORMAT = (
    "Responda somente com uma lista JSON. Cada item tem: \"argumento\" (a tese, em uma frase); "
    "\"premissas\" (fatos que a tese pressupõe, como a peça os afirma, não conclusões); \"secao\" (o nome exato "
    "de uma das seções informadas); \"artigos\" (dispositivos e súmulas citados para a tese, como "
    "\"Art. 413 do Código Civil\"). Cada tese distinta é um item próprio. Use apenas o texto da peça. "
    "Não invente fatos nem dispositivos. Não liste pedidos, só teses. Máximo de 8 itens."
)
EXTRACT_PROMPTS = {
    "acusação": "Você identifica as teses do polo ativo (acusação): o que a parte autora pede e alega, conforme "
                "a peça. Use as seções listadas em \"seções_da_inicial\" como fonte principal. " + EXTRACT_FORMAT,
    "defesa": "Você identifica as teses do polo passivo (defesa): o que a parte ré alega para se defender, "
              "conforme a peça. " + EXTRACT_FORMAT,
}


def clean_text(value, limit):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def br(value):
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def cnpj_ok(value):
    digits = [int(c) for c in re.sub(r"\D", "", value or "")]
    if len(digits) != 14 or len(set(digits)) == 1:
        return False

    def check(size):
        weights = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2] if size == 12 else [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        rest = sum(d * w for d, w in zip(digits[:size], weights)) % 11
        return 0 if rest < 2 else 11 - rest

    return check(12) == digits[12] and check(13) == digits[13]


def internal_checks(record, text):
    """Verificações pelo código (camada 3). Cada uma diz o que foi conferido e o resultado."""
    checks = []

    def add(category, status, title, detail=""):
        checks.append({"categoria": category, "status": status, "titulo": title, "detalhe": detail})

    cnj = record.get("cnj")
    if cnj:
        add("Número do processo", "ok" if cnj["valid"] else "falha", "Número CNJ",
            "Dígito verificador conferido." if cnj["valid"] else f"Dígito esperado: {cnj['expected_check']}.")
    value = record.get("value")
    add("Valor da causa", "ok" if value else "atencao", "Valor da causa",
        value["text"] if value else "Não identificado na peça.")

    percent, contract = PENALTY.search(text), CONTRACT_VALUE.search(text)
    rate = float(percent[1].replace(",", ".")) if percent else 0
    if value and rate > 0:
        claimed = value["amount"]
        if contract:
            expected = round(money(contract[1]) * rate / 100, 2)
            ok = abs(expected - claimed) < 0.5
            add("Cálculos contratuais", "ok" if ok else "falha", f"Multa de {percent[1]}% sobre o valor do contrato",
                f"Contrato declarado R$ {contract[1]}; {percent[1]}% dá R$ {br(expected)}; valor da causa R$ {br(claimed)}.")
        else:
            add("Cálculos contratuais", "atencao", "Base da multa não declarada",
                f"A peça atribui R$ {br(claimed)} à multa de {percent[1]}%, o que pressupõe contrato de "
                f"R$ {br(claimed / (rate / 100))}. A peça não declara o valor do contrato: conferir no instrumento.")
    else:
        add("Cálculos contratuais", "não verificável", "Multa e valor da causa",
            "Percentual de multa ou valor da causa não identificados.")

    dates, invalid = [], []
    for m in NUMERIC_DATE.finditer(text):
        dates.append(m[0])
        try:
            calendar_date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            invalid.append(m[0])
    for m in LONG_DATE.finditer(text):
        dates.append(m[0])
        month = MONTHS.get(normalize(m[2]))
        try:
            calendar_date(int(m[3]), month, int(m[1]))
        except (TypeError, ValueError):
            invalid.append(m[0])
    if invalid:
        add("Datas processuais", "falha", "Datas que não existem no calendário", "; ".join(invalid))
    elif dates:
        add("Datas processuais", "ok", "Datas da peça", f"{len(dates)} datas, todas válidas no calendário.")
    else:
        add("Datas processuais", "atencao", "Datas da peça", "Nenhuma data identificada.")

    parties = [p for p in record.get("parties", []) if p.get("cnpj")]
    if not parties:
        add("Partes e CNPJs", "atencao", "CNPJ das partes", "Nenhum CNPJ identificado na peça.")
    by_cnpj = {}
    for p in parties:
        by_cnpj.setdefault(p["cnpj"], []).append(p["name"])
    for p in parties:
        if not cnpj_ok(p["cnpj"]):
            add("Partes e CNPJs", "falha", f"CNPJ de {p['name']} com dígito verificador inválido", p["cnpj"])
    for cnpj, names in by_cnpj.items():
        if len(set(names)) > 1:
            add("Partes e CNPJs", "falha", "CNPJ idêntico para partes distintas", f"{cnpj}: {' × '.join(names)}")
    if parties and all(cnpj_ok(p["cnpj"]) for p in parties) and all(len(v) == 1 for v in by_cnpj.values()):
        add("Partes e CNPJs", "ok", "CNPJs das partes", "Dígitos verificadores válidos e distintos entre as partes.")

    requests = [item["text"] for item in record.get("requests") or []]
    bare = [r for r in requests if not CITES.search(r)]
    if requests and bare:
        add("Pedidos sem fundamentação", "atencao", f"{len(bare)} de {len(requests)} pedidos sem fundamento citado",
            " · ".join(clean_text(r, 400) for r in bare))
    elif requests:
        add("Pedidos sem fundamentação", "ok", "Pedidos", "Todos citam fundamento.")
    cited = sorted({n.replace(".", "") for n in re.findall(r"\bart\.?\s*(\d[\d.]*)", " ".join(requests), re.I)})
    if cited and not record.get("corpus"):
        add("Pedidos sem fundamentação", "não verificável", "Artigos dos pedidos", "Acervo normativo não importado.")
    elif cited:
        known = {a["label"][4:].strip().replace(".", "") for n in record.get("norms", []) for a in n["articles"]}
        missing = [n for n in cited if n not in known]
        if missing:
            add("Pedidos sem fundamentação", "atencao", "Artigo citado no pedido não conferido no acervo",
                ", ".join(f"Art. {n}" for n in missing))
        else:
            add("Pedidos sem fundamentação", "ok", "Artigos citados nos pedidos", "Conferidos no acervo.")

    for alert in record.get("alerts", []):
        if alert["kind"] in ALERT_CHECKS:
            add(ALERT_CHECKS[alert["kind"]], "falha" if alert["level"] == "alta" else "atencao",
                alert["title"], alert.get("detail", ""))
    return checks


def parse_list(answer):
    if not answer:
        return None
    start, end = answer.find("["), answer.rfind("]")
    if start < 0 or end < start:
        return None
    try:
        items = json.loads(answer[start:end + 1])
    except ValueError:
        return None
    return items if isinstance(items, list) else None


def valid_argument(item, side, sections):
    """Item da extração aceito só com seção existente e ao menos uma premissa. O lado é o da chamada."""
    if not isinstance(item, dict):
        return None
    section = item.get("secao")
    if not isinstance(section, str) or section not in sections:
        return None
    argument = clean_text(item.get("argumento"), 300)
    raw = item.get("premissas")
    raw = [raw] if isinstance(raw, str) else raw  # a NeuraLake às vezes devolve uma premissa como texto único
    premises = [clean_text(p, 300) for p in (raw if isinstance(raw, list) else []) if isinstance(p, str)]
    premises = [p for p in premises if p][:MAX_PREMISES]
    raw = item.get("artigos")
    raw = [raw] if isinstance(raw, str) else raw
    articles = [clean_text(a, 120) for a in (raw if isinstance(raw, list) else []) if isinstance(a, str)][:8]
    if not argument or not premises:
        return None
    return {"lado": side, "argumento": argument, "premissas": premises, "secao": section, "artigos": articles}


def presenter(record, document):
    """Quem apresentou a peça analisada: o polo registrado nela e as partes desse polo."""
    side = (document.get("metadata") or {}).get("side")
    names = [p["name"] for p in record.get("parties", []) if p.get("side") == side]
    return f"{side}: {' e '.join(names)}" if side and names else "não identificado"


def extract(text, sections, record, names=(), log=None, only=None, who="não identificado"):
    """Argumentos e premissas da peça (camada 1), uma chamada por lado. Cada lado tem até duas tentativas:
    a segunda só ocorre se a primeira não trouxe JSON ou nenhum argumento utilizável. None se o lado não
    devolver JSON nas duas tentativas."""
    initial = [name for name in sections if re.search(r"inicial|s[íi]ntese", name, re.I)]
    found = []
    for side, prompt in EXTRACT_PROMPTS.items():
        payload = {"quem_apresentou": who, "secoes": list(sections),
                   "seções_da_inicial": initial, "peca": text[:12000]}
        message = [{"role": "system", "content": prompt},
                   {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        side_found, parsed = [], False
        for _ in range(2):
            items = parse_list(chat(message, max_tokens=1500, timeout=60, purpose="consistência · argumentos",
                                    names=names, log=log, only=only))
            if items is None:
                continue
            parsed = True
            side_found = [arg for item in items if (arg := valid_argument(item, side, sections))][:MAX_PER_SIDE]
            if side_found:
                break
        if not parsed:
            return None
        found += side_found
    for arg in found:
        own = citations_in(f"{arg['argumento']} {' '.join(arg['premissas'])}")
        arg["artigos"] = list(dict.fromkeys(arg["artigos"] + own))[:8]
        arg["origem_artigos"] = "tese" if arg["artigos"] else None
        if not arg["artigos"]:
            # Sem dispositivo na própria tese: os citados na seção são os que a sustentam.
            arg["artigos"] = citations_in(sections[arg["secao"]])[:6]
            arg["origem_artigos"] = "seção" if arg["artigos"] else None
    return [{"id": f"ARG-{i}", **arg} for i, arg in enumerate(found[:MAX_ARGUMENTS], 1)]


def citations_in(text):
    """Citações do acervo num texto, cada uma em forma que `law_status` reconhece (norma, artigo ou súmula)."""
    norms, precedents = references(text or "")
    out = []
    for item in norms:
        out += [f"{item['text']}, {label}" for label in item["articles"]] or [item["text"]]
    return out + [p["text"] for p in precedents]


def sources(s, record):
    """Fontes documentais para a camada 2: documentos do acervo (não as peças da própria sala nem outros processos)."""
    found = []
    room = set(record.get("documents", []))
    for doc in s.all("documents"):
        if doc["id"] in room or (doc.get("metadata") or {}).get("classification") == "processo":
            continue
        found.append({"id": doc["id"], "title": doc["title"], "status": doc.get("status", ""),
                      "content": doc["content"][:4000]})
    found = found[:MAX_SOURCES]
    timeline = "\n".join(f"{item['date']} — {item['text']}" for item in record.get("timeline", []))
    if timeline:
        found.append({"id": "LINHA-DO-TEMPO", "title": "Linha do tempo extraída da peça",
                      "status": "extraída da própria peça; não é prova independente", "content": timeline})
    return found


def state_text(found):
    return "\n\n".join(f"[{d['id']}] {d['title']} ({d['status']})\n{d['content']}" for d in found)


def questions(arguments, found):
    """Duas perguntas por premissa: o resultado (compatível, contraditório ou sem evidência) e a fonte que a comprova."""
    labels = {d["id"]: d["title"][:120] for d in found}
    labels["nenhuma"] = "nenhuma fonte comprova a premissa"
    spec = {}
    for arg in arguments:
        for index, premise in enumerate(arg["premissas"], 1):
            base = f"{arg['id']}-P{index}"
            spec[f"{base}-R"] = {
                "type": "choice",
                "instructions": f"Premissa do argumento ({arg['lado']}): {premise['texto']} Compare-a com as fontes "
                                "do estado e escolha o resultado.",
                "criteria": {"compatível": "as fontes confirmam a premissa",
                             "contraditório": "as fontes dizem o contrário da premissa",
                             "sem evidência": "as fontes não tratam do fato"}}
            spec[f"{base}-F"] = {"type": "choice",
                                 "instructions": f"Qual fonte do estado comprova a premissa: {premise['texto']}",
                                 "criteria": labels}
    return spec


def verify(arguments, found, names=(), log=None, secret=False):
    """Premissas contra as fontes pelo Jev (camada 2). Preenche resultado, probabilidade, confiança e fonte.
    Só envia se o Jev estiver ligado, o provedor TypeSafe aprovado e a chave configurada; o texto sai mascarado.
    Em sala com segredo de justiça, nunca envia."""
    if secret:
        return {"status": "bloqueada", "motivo": "Segredo de justiça: envio ao Jev bloqueado."}
    if not jev.enabled():
        return {"status": "desativada", "motivo": "Verificação pelo Jev desativada. Defina LEXGRAPH_JEV=1 quando a "
                                                  "política de dados estiver aprovada."}
    if not governance.approved("typesafe"):
        return {"status": "bloqueada", "motivo": "O provedor TypeSafe não está em LEXGRAPH_APPROVED_PROVIDERS."}
    key = jev.api_key()
    if not key:
        return {"status": "indisponível", "motivo": "TYPESAFE_API_KEY não configurada."}
    spec = questions(arguments, found)
    if not spec:
        return {"status": "concluída", "perguntas": 0, "motivo": "Nenhuma premissa para verificar."}
    state, masked = governance.mask(state_text(found), names)
    reason = None
    try:
        answers = jev.ask(state, spec, key)
    except jev.JevError as error:
        answers, reason = None, str(error)
    status = "ok" if answers is not None else "falha"
    if log is not None:
        log.append({"purpose": "consistência · premissas (Jev)", "prompt_version": "jev", "sha256": governance.digest(spec),
                    "bytes": len(state.encode()), "documents": [d["id"] for d in found], "masked": masked,
                    "attempts": [{"provider": "typesafe", "status": status, "latency_ms": 0}],
                    "provider": "typesafe" if answers is not None else None, "model": jev.MODEL,
                    "status": "ok" if answers is not None else "indisponível", "latency_ms": 0})
    if answers is None:
        return {"status": "indisponível", "motivo": reason}
    titles = {d["id"]: d["title"] for d in found}
    for arg in arguments:
        for index, premise in enumerate(arg["premissas"], 1):
            base = f"{arg['id']}-P{index}"
            verdict = answers.get(f"{base}-R") or {}
            source = (answers.get(f"{base}-F") or {}).get("choice")
            choice, confidence = verdict.get("choice"), verdict.get("confidence")
            if choice in VERDICTS:
                premise["resultado"] = choice
                premise["probabilidade"] = (verdict.get("probabilities") or {}).get(choice)
                premise["confianca"] = confidence
            premise["fonte"] = {"id": source, "titulo": titles[source]} if source in titles else None
            premise["revisar"] = (confidence is None or confidence < LOW_CONFIDENCE or choice not in VERDICTS
                                  or (choice != "sem evidência" and premise["fonte"] is None))
    return {"status": "concluída", "perguntas": len(spec), "motivo": None}


ARTICLE_STATES = {"não localizado": "artigo não localizado no texto da norma", "revogado": "dispositivo revogado"}


def law_status(argument, record):
    """Situação de cada citação da tese conforme o acervo. Usa o mesmo reconhecimento de citações da
    peça (aliases como CPC/73 e súmulas incluídas), e compara com as normas e precedentes já conferidos."""
    norms = {}
    for n in record.get("norms", []):
        found = re.search(r"-(\d+)-(\d{4})", n["id"])
        if found:
            norms[found.groups()] = n
    precedents = {p["id"]: p for p in record.get("precedents", []) if p.get("id")}
    result = []
    for citation in argument["artigos"]:
        found_norms, found_precedents = references(citation)
        hits = []
        for item in found_norms:
            _, num, year = item["ref"]
            node = next((n for (n_num, n_year), n in norms.items()
                         if int(n_num) == num and (year is None or int(n_year) == year)), None)
            if not node:
                hits.append({"norma": item["text"], "artigo": None, "status": "não conferido no acervo"})
                continue
            for label in item["articles"] or [None]:
                article = next((a for a in node["articles"] if a["label"] == label), None)
                if label is None:
                    hits.append({"id": node["id"], "norma": node["short"], "artigo": None, "status": node["status"]})
                elif article is None:
                    hits.append({"id": node["id"], "norma": node["short"], "artigo": label, "status": "não conferido no acervo"})
                else:
                    status = ARTICLE_STATES.get(article.get("state"), node["status"])
                    hits.append({"id": node["id"], "norma": node["short"], "artigo": label, "status": status})
        for item in found_precedents:
            node = precedents.get(item["id"])
            hits.append({"id": node["id"], "norma": node["label"], "artigo": None, "status": node["status"]} if node
                        else {"norma": item["text"], "artigo": None, "status": "precedente não localizado no acervo"})
        result.extend(hits or [{"norma": citation, "artigo": None, "status": "não reconhecida como norma"}])
    # Uma mesma norma citada de duas formas (ex.: "Art. 72 da LGPD" e "LGPD, Art. 72") aparece uma vez.
    return list({(h["norma"], h["artigo"], h["status"]): h for h in result}.values())


def run(record, document, found, names=(), log=None, only=None):
    """Pipeline completo. Falhas de uma camada não impedem as outras. Sala em segredo: IA só com `only` e sem Jev."""
    checks = internal_checks(record, document["content"])
    arguments = extract(document["content"], document["sections"], record, names, log, only=only,
                        who=presenter(record, document))
    if arguments is None:
        layer1 = {"status": "indisponível", "fornecedor": "NeuraLake", "argumentos": 0,
                  "motivo": "A resposta não trouxe uma lista JSON utilizável. Tente novamente."}
        return {"camada_1": layer1, "camada_2": {"status": "não executada", "motivo": "Sem argumentos."},
                "camada_3": {"verificações": checks}, "argumentos": []}
    for arg in arguments:
        arg["premissas"] = [{"texto": p, "resultado": "não verificado", "probabilidade": None, "confianca": None,
                             "fonte": None, "revisar": True} for p in arg["premissas"]]
    layer2 = (verify(arguments, found, names, log, secret=bool(record.get("secret"))) if arguments
              else {"status": "não executada", "motivo": "Sem argumentos."})
    for arg in arguments:
        arg["leis"] = law_status(arg, record)
    missing = [side for side in EXTRACT_PROMPTS if not any(a["lado"] == side for a in arguments)]
    if not arguments:
        layer1 = {"status": "sem argumentos", "fornecedor": "NeuraLake", "argumentos": 0,
                  "motivo": "Nenhum argumento identificado."}
    else:
        layer1 = {"status": "parcial" if missing else "concluída", "fornecedor": "NeuraLake",
                  "argumentos": len(arguments),
                  "motivo": f"Nenhum argumento identificado para {' e '.join(missing)}. Refaça a análise ou confira a peça."
                  if missing else None}
    return {"camada_1": layer1, "camada_2": {**layer2, "fornecedor": "Jev"}, "camada_3": {"verificações": checks},
            "argumentos": arguments}
