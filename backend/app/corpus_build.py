"""Constrói o banco DuckDB do acervo normativo a partir do clone de ctresb/leis.

    python -m backend.app.corpus_build [--source data/leis] [--output data/leis.duckdb]

Etapas: (1) processos paralelos leem cada Markdown, extraem metadados e citações e gravam
lotes JSONL; (2) o DuckDB carrega os lotes, resolve cada citação para uma norma do acervo e
agrega as arestas; (3) cria índices e a busca BM25. O banco é escrito em um arquivo temporário
e só substitui o anterior no final.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from .corpus import DEFAULT_DB, DEFAULT_SOURCE, ESFERA, citations, describe, outline, parse

NORM_COLUMNS = {
    "id": "VARCHAR", "path": "VARCHAR", "titulo": "VARCHAR", "label": "VARCHAR", "tipo": "VARCHAR",
    "kind": "VARCHAR", "numero": "VARCHAR", "num": "VARCHAR", "data": "VARCHAR", "ano": "VARCHAR",
    "esfera": "VARCHAR", "juris": "VARCHAR", "uf": "VARCHAR", "municipio": "VARCHAR", "orgao": "VARCHAR",
    "tribunal": "VARCHAR", "ementa": "VARCHAR", "situacao": "VARCHAR", "revogada": "BOOLEAN",
    "urn": "VARCHAR", "fonte": "VARCHAR", "chars": "BIGINT", "busca": "VARCHAR",
}
CITE_COLUMNS = {
    "src": "VARCHAR", "juris": "VARCHAR", "state": "VARCHAR", "kind": "VARCHAR", "scope": "VARCHAR",
    "num": "BIGINT", "year": "INTEGER", "rel": "VARCHAR", "article": "VARCHAR", "n": "INTEGER",
}


def walk(source):
    """Caminhos relativos dos Markdown de normas, sem pastas auxiliares (`_fonte`, `_indice`…)."""
    if (source / "constituicao.md").is_file():
        yield "constituicao.md"
    for top in ESFERA:
        for folder, dirs, files in os.walk(source / top):
            dirs[:] = sorted(d for d in dirs if not d.startswith(("_", ".")))
            base = Path(folder).relative_to(source).as_posix()
            for name in sorted(files):
                if name.endswith(".md") and not name.startswith("_"):
                    yield f"{base}/{name}"


def work(task):
    source, paths, out, index = task
    done = failed = 0
    with open(out / f"norms-{index:05}.jsonl", "w", encoding="utf-8") as norms, \
            open(out / f"cites-{index:05}.jsonl", "w", encoding="utf-8") as cites:
        for relative in paths:
            try:
                text = (source / relative).read_text(encoding="utf-8", errors="replace")
                meta, body = parse(text)
                row = describe(relative, meta, body)
            except (OSError, ValueError):
                failed += 1
                continue
            norms.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            state = row["uf"] if row["juris"] != "BR" and row["uf"] else "BR"
            for kind, scope, num, year, rel, article, n in citations(body, outline(body)):
                if num is None or num > 10**9:
                    continue
                cites.write(json.dumps({"src": row["id"], "juris": row["juris"], "state": state, "kind": kind,
                                        "scope": scope, "num": num, "year": year, "rel": rel,
                                        "article": article, "n": n}, ensure_ascii=False) + "\n")
            done += 1
    return done, failed


def columns(spec):
    return "{" + ", ".join(f"'{k}': '{v}'" for k, v in spec.items()) + "}"


def build(source=DEFAULT_SOURCE, output=DEFAULT_DB, workers=None, limit=None, chunk=1500, log=print):
    import duckdb

    source, output = Path(source).resolve(), Path(output).resolve()
    started = time.time()
    paths = list(walk(source))
    if limit:
        paths = paths[:limit]
    if not paths:
        raise SystemExit(f"Nenhuma norma encontrada em {source}. Clone ctresb/leis antes de importar.")
    log(f"{len(paths):,} arquivos em {source}")
    parts = output.with_name(output.name + ".parts")
    shutil.rmtree(parts, ignore_errors=True)
    parts.mkdir(parents=True)
    tasks = [(source, paths[i:i + chunk], parts, i // chunk) for i in range(0, len(paths), chunk)]
    done = failed = 0
    with ProcessPoolExecutor(workers or max(1, (os.cpu_count() or 2) - 1)) as pool:
        futures = [pool.submit(work, task) for task in tasks]
        step = max(1, len(futures) // 20)
        for i, future in enumerate(as_completed(futures), 1):
            ok, bad = future.result()
            done, failed = done + ok, failed + bad
            if i % step == 0 or i == len(futures):
                log(f"  leitura {done + failed:,}/{len(paths):,} ({time.time() - started:.0f}s)")

    building = output.with_name(output.name + ".building")
    for leftover in (building, building.with_name(building.name + ".wal")):
        leftover.unlink(missing_ok=True)
    con = duckdb.connect(str(building))
    con.execute(f"SET temp_directory = '{(parts / 'duckdb').as_posix()}'")
    con.execute("SET preserve_insertion_order = false")
    glob = (parts / "norms-*.jsonl").as_posix()
    log("Carregando normas…")
    con.execute(f"""
        CREATE TABLE raw_norms AS SELECT * FROM read_json('{glob}', format = 'newline_delimited',
            columns = {columns(NORM_COLUMNS)})""")
    log("Carregando citações…")
    con.execute(f"""
        CREATE TABLE cites AS SELECT row_number() OVER () AS cid, *
        FROM read_json('{(parts / 'cites-*.jsonl').as_posix()}', format = 'newline_delimited',
            columns = {columns(CITE_COLUMNS)})""")
    log("Resolvendo citações…")
    # Uma citação aponta para a norma da mesma espécie e número; o ano, quando citado, precisa
    # coincidir. Sem escopo explícito, a própria jurisdição tem preferência sobre a estadual e a federal.
    con.execute("""
        CREATE TABLE resolved AS
        SELECT c.src, k.id AS dst, c.rel, c.article, c.n
        FROM cites c JOIN (
            SELECT id, kind, TRY_CAST(num AS BIGINT) AS num, juris,
                   coalesce(year(TRY_CAST(data AS DATE)), TRY_CAST(ano AS INTEGER)) AS year,
                   TRY_CAST(data AS DATE) AS data
            FROM raw_norms WHERE kind IS NOT NULL
        ) k ON k.kind = c.kind AND k.num = c.num AND (c.year IS NULL OR k.year = c.year)
           AND (   (k.juris = 'BR' AND (c.scope IS NULL OR c.scope = 'federal'))
                OR (k.juris = c.juris AND c.juris <> 'BR' AND (c.scope IS NULL OR c.scope <> 'federal'))
                OR (k.juris = c.state AND c.juris <> c.state AND (c.scope IS NULL OR c.scope = 'estadual')))
        QUALIFY row_number() OVER (PARTITION BY c.cid ORDER BY
            CASE WHEN k.juris = c.juris THEN 0 WHEN k.juris = c.state THEN 1 ELSE 2 END,
            k.data DESC NULLS LAST, k.id) = 1""")
    log("Agregando arestas…")
    con.execute("""
        CREATE TABLE edges AS
        WITH e AS (
            SELECT CASE WHEN rel IN ('amended_by', 'revoked_by') THEN dst ELSE src END AS source,
                   CASE WHEN rel IN ('amended_by', 'revoked_by') THEN src ELSE dst END AS target,
                   CASE WHEN rel IN ('amends', 'amended_by') THEN 'NORM_AMENDS_NORM'
                        WHEN rel IN ('revokes', 'revoked_by') THEN 'NORM_REVOKES_NORM'
                        ELSE 'NORM_CITES_NORM' END AS type,
                   src AS doc, article, n
            FROM resolved WHERE src <> dst
        ), best AS (
            SELECT source, target, type, sum(n)::INTEGER AS n,
                   arg_max({'doc': doc, 'article': article}, n) AS origin
            FROM e GROUP BY source, target, type
        )
        SELECT source, target, type, n, origin.doc AS doc, origin.article AS article
        FROM best ORDER BY source, target""")
    con.execute("DROP TABLE resolved")
    con.execute("DROP TABLE cites")
    log("Normalizando tabela de normas…")
    con.execute("""
        CREATE TABLE norms AS
        SELECT r.id, r.path, r.titulo, r.label, r.tipo, r.kind, r.numero, TRY_CAST(r.num AS BIGINT) AS num,
               TRY_CAST(r.data AS DATE) AS data,
               coalesce(year(TRY_CAST(r.data AS DATE)), TRY_CAST(r.ano AS INTEGER)) AS ano,
               r.esfera, r.juris, r.uf, r.municipio, r.orgao, r.tribunal, r.ementa, r.situacao, r.revogada,
               r.urn, r.fonte, r.chars, r.busca,
               coalesce(i.n, 0)::INTEGER AS in_degree, coalesce(o.n, 0)::INTEGER AS out_degree
        FROM raw_norms r
        LEFT JOIN (SELECT target AS id, count(*) AS n FROM edges GROUP BY target) i USING (id)
        LEFT JOIN (SELECT source AS id, count(*) AS n FROM edges GROUP BY source) o USING (id)
        ORDER BY r.id""")
    con.execute("DROP TABLE raw_norms")
    log("Criando índices…")
    con.execute("CREATE UNIQUE INDEX norms_id ON norms(id)")
    con.execute("CREATE INDEX norms_key ON norms(kind, num)")
    con.execute("CREATE INDEX edges_source ON edges(source)")
    con.execute("CREATE INDEX edges_target ON edges(target)")
    search = "substring"
    try:
        log("Criando índice de busca BM25…")
        con.execute("INSTALL fts")
        con.execute("LOAD fts")
        con.execute("""PRAGMA create_fts_index('norms', 'id', 'busca', stemmer = 'portuguese', stopwords = 'none',
                       ignore = '(\\.|[^a-z0-9])+', strip_accents = 1, lower = 1, overwrite = 1)""")
        search = "bm25"
    except duckdb.Error as exc:
        log(f"  Busca BM25 indisponível ({exc}). A API usará busca por substring.")
    try:
        commit = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True,
                                text=True, timeout=30).stdout.strip() or None
    except OSError:
        commit = None
    norms, edges = con.execute("SELECT (SELECT count(*) FROM norms), (SELECT count(*) FROM edges)").fetchone()
    info = {"built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source_commit": commit,
            "files": str(len(paths)), "failed": str(failed), "search_index": search,
            "seconds": str(round(time.time() - started))}
    con.execute("CREATE TABLE info (key VARCHAR, value VARCHAR)")
    con.executemany("INSERT INTO info VALUES (?, ?)", [[k, v] for k, v in info.items()])
    con.execute("CHECKPOINT")
    con.close()
    shutil.rmtree(parts, ignore_errors=True)
    try:
        os.replace(building, output)
    except PermissionError:
        raise SystemExit(f"O banco novo está em {building}, mas {output} está em uso. "
                         "Pare o backend e renomeie o arquivo, ou rode a importação de novo.") from None
    log(f"{norms:,} normas e {edges:,} arestas em {output} ({time.time() - started:.0f}s; {failed} falhas de leitura)")
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(description="Importa o acervo ctresb/leis para o DuckDB do LexGraph.")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="clone de ctresb/leis")
    parser.add_argument("--output", type=Path, default=DEFAULT_DB, help="arquivo DuckDB de saída")
    parser.add_argument("--workers", type=int, default=None, help="processos de leitura")
    parser.add_argument("--limit", type=int, default=None, help="importa só os N primeiros arquivos (teste)")
    args = parser.parse_args(argv)
    build(args.source, args.output, args.workers, args.limit, log=lambda m: print(m, flush=True))


if __name__ == "__main__":
    sys.exit(main())
