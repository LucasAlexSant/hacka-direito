"""Configuração: variável de ambiente ou o `.env` da raiz do projeto (lido uma vez por alteração do arquivo)."""
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=4)
def _dotenv(path, mtime):
    values = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def setting(name, default=""):
    value = os.getenv(name)
    if value is not None:
        return value.strip()
    path = ROOT / ".env"
    if path.is_file():
        return _dotenv(str(path), path.stat().st_mtime_ns).get(name, default)
    return default
