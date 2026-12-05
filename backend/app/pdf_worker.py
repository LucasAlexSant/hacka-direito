"""Processo filho de leitura de PDF, chamado por `processes.pdf_pages`.

Lê o PDF da entrada padrão e escreve JSON na saída padrão. Roda fora da API, com tempo limite, para que um
arquivo malicioso ou malformado não trave o servidor.
"""
import io
import json
import sys

MAX_PAGES = 500


def emit(body, code):
    sys.stdout.buffer.write(json.dumps(body, ensure_ascii=False).encode("utf-8"))
    return code


def main():
    payload = sys.stdin.buffer.read()
    try:
        from pypdf import PdfReader
    except ImportError:
        return emit({"error": "unavailable"}, 3)
    try:
        reader = PdfReader(io.BytesIO(payload))
        if reader.is_encrypted and not reader.decrypt(""):
            return emit({"error": "encrypted"}, 2)
        pages = [page.extract_text() or "" for page in reader.pages[:MAX_PAGES]]
    except Exception:
        return emit({"error": "invalid"}, 2)
    return emit({"pages": pages}, 0)


if __name__ == "__main__":
    sys.exit(main())
