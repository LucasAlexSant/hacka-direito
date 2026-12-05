"""Prazos processuais (CPC/2015): dias úteis, feriados e recesso forense.

- Art. 219: na contagem em dias úteis, só contam os dias úteis.
- Art. 224: exclui-se o dia do começo e inclui-se o do vencimento; se o vencimento cair em dia sem
  expediente, prorroga-se para o primeiro dia útil seguinte.
- Art. 220: suspende-se o curso dos prazos processuais de 20 de dezembro a 20 de janeiro, inclusive.

Feriados nacionais: fixos e móveis (Carnaval, Sexta-feira Santa, Corpus Christi), incluindo o Dia da
Consciência Negra (Lei 14.759/2023). Feriados estaduais, municipais e de cada tribunal vêm de
`data/feriados.json`, mantido pelo responsável: `{"TJSP": ["2026-07-09", ...]}`. Pontos facultativos não entram
no cálculo sem constar desse arquivo.
Dias corridos são contados sem recesso e sem feriados, prorrogando-se só o vencimento em dia sem expediente.
"""
import json
from datetime import date, timedelta
from functools import lru_cache

from .config import ROOT

UNITS = {"dias úteis": "úteis", "dias uteis": "úteis", "dia útil": "úteis", "dias corridos": "corridos",
         "dias": "úteis"}
FIXED = {(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)}


def easter(year):
    """Domingo de Páscoa (algoritmo de Meeus/Jones/Butcher)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache(maxsize=64)
def national(year):
    easter_day = easter(year)
    movable = {easter_day - timedelta(days=48), easter_day - timedelta(days=47),  # Carnaval
               easter_day - timedelta(days=2), easter_day + timedelta(days=60)}  # Sexta-feira Santa e Corpus Christi
    return {date(year, month, day) for month, day in FIXED} | movable


@lru_cache(maxsize=1)
def local_holidays():
    path = ROOT / "data" / "feriados.json"
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {court.upper(): {date.fromisoformat(day) for day in days} for court, days in raw.items()}


def recess(day):
    return (day.month == 12 and day.day >= 20) or (day.month == 1 and day.day <= 20)


def holiday(day, tribunal=None):
    return day in national(day.year) or (tribunal is not None and day in local_holidays().get(tribunal.upper(), set()))


def is_business(day, tribunal=None):
    return day.weekday() < 5 and not holiday(day, tribunal) and not recess(day)


def next_business(day, tribunal=None):
    while not (day.weekday() < 5 and not holiday(day, tribunal)):
        day += timedelta(days=1)
    return day


def add_business(start, days, tribunal=None):
    """Vencimento de um prazo de `days` dias úteis contados do dia seguinte a `start` (art. 224)."""
    if days < 1:
        raise ValueError("O prazo deve ter ao menos um dia.")
    current, counted = start, 0
    while counted < days:
        current += timedelta(days=1)
        if is_business(current, tribunal):
            counted += 1
    return next_business(current, tribunal)


def business_days_between(start, end, tribunal=None):
    """Dias úteis de `start` (exclusive) até `end` (inclusive). Negativo quando `end` é anterior a `start`: então
    conta os dias úteis de `end` (exclusive) até `start` (inclusive), ou seja, quantos dias úteis se passaram."""
    if end >= start:
        return sum(is_business(start + timedelta(days=n), tribunal) for n in range(1, (end - start).days + 1))
    return -sum(is_business(end + timedelta(days=n), tribunal) for n in range(1, (start - end).days + 1))


def deadline(publication, amount, unit="dias úteis", tribunal=None):
    """Prazo calculado a partir da data de publicação ou intimação, com a explicação da contagem."""
    base = UNITS.get(unit.strip().lower())
    if base is None:
        raise ValueError("Unidade não suportada: use dias úteis ou dias corridos.")
    if base == "úteis":
        due = add_business(publication, amount, tribunal)
        counted_from = publication + timedelta(days=1)
        skipped = [d.isoformat() for d in (publication + timedelta(days=n) for n in range(1, (due - publication).days + 1))
                   if d.weekday() < 5 and holiday(d, tribunal)]
        suspended = sum(recess(publication + timedelta(days=n)) for n in range(1, (due - publication).days + 1))
        rule = ("Contagem em dias úteis (CPC, art. 219), excluído o dia da publicação (art. 224), "
                "com suspensão no recesso de 20/12 a 20/1 (art. 220).")
    else:
        due = publication + timedelta(days=amount)
        counted_from = publication + timedelta(days=1)
        skipped, suspended = [], 0
        rule = "Contagem em dias corridos, excluído o dia da publicação."
    shifted = next_business(due, tribunal)
    if shifted != due:
        rule += f" Vencimento em dia sem expediente prorrogado para {shifted.isoformat()}."
    return {"publicacao": publication.isoformat(), "inicio": counted_from.isoformat(),
            "vencimento": shifted.isoformat(), "prazo": amount, "unidade": base, "tribunal": tribunal,
            "feriados_excluidos": skipped, "dias_em_recesso": suspended, "regra": rule}
