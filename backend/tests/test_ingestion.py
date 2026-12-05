from hashlib import sha256
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import create_engine

from backend.app.ingestion import parse_upload
from backend.app.main import create_app


def pdf_bytes(*pages, password=None):
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=300, height=400)
        stream = DecodedStreamObject()
        if text is None:
            stream.set_data(b"q 100 0 0 100 10 10 cm BI /W 2 /H 2 /BPC 8 /CS /G ID \x00\xff\x00\xff EI Q")
        else:
            font = DictionaryObject({NameObject("/Subtype"): NameObject("/Type1"),
                                     NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            })
            stream.set_data(f"BT /F1 12 Tf 20 360 Td ({text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    if password:
        writer.encrypt(password)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.fixture
def client(tmp_path):
    db = create_engine(f"sqlite:///{tmp_path / 'ingestion.sqlite'}")
    with TestClient(create_app(db)) as test:
        yield test
    db.dispose()


def upload_pdf(client, payload, filename):
    return client.post("/api/documents/upload", files={"file": (filename, payload, "application/pdf")})


def test_pdf_upload_preserves_bytes_pages_and_deduplicates(client):
    payload = pdf_bytes("CONTRATO DE SERVICOS", None, "DataCloud - CTR-2026-042 - Abacaxi")
    uploaded = upload_pdf(client, payload, "contrato.pdf")
    assert uploaded.status_code == 200, uploaded.text
    result = uploaded.json()
    assert result["sections"] == {"Página 1": "CONTRATO DE SERVICOS", "Página 3": "DataCloud - CTR-2026-042 - Abacaxi"}
    assert result["section_pages"] == {"Página 1": 1, "Página 3": 3}
    assert result["ingestion"]["page_count"] == 3
    assert result["ingestion"]["warnings"]
    assert result["ingestion"]["suggested_type"] == "Contrato"
    assert result["original"]["sha256"] == sha256(payload).hexdigest()
    original = client.get(result["original"]["url"])
    assert original.content == payload
    assert original.headers["content-type"] == "application/pdf"
    assert original.headers["content-disposition"].startswith("inline;")
    assert client.get(result["original"]["download_url"]).headers["content-disposition"].startswith("attachment;")
    duplicate = upload_pdf(client, payload, "nome-alternativo.pdf").json()
    assert duplicate["id"] == result["id"] and duplicate["ingestion"]["duplicate"]
    assert client.get("/api/documents?q=Abacaxi").json()[0]["id"] == result["id"]


def test_image_pdf_keeps_original_and_remains_searchable_by_name(client):
    payload = pdf_bytes(None)
    name = "Qual política de contratação está vigente.pdf"
    uploaded = upload_pdf(client, payload, name)
    assert uploaded.status_code == 200, uploaded.text
    result = uploaded.json()
    assert result["sections"] == {} and not result["ingestion"]["indexed"]
    assert "OCR" in result["ingestion"]["warnings"][0]
    assert client.get(result["original"]["url"]).content == payload
    matches = client.get("/api/documents", params={"q": name}).json()
    assert matches[0]["id"] == result["id"]
    benchmark = client.post("/api/evaluation/run", json={"k": 5})
    assert benchmark.status_code == 200, benchmark.text
    assert benchmark.json()["rows"][0]["documents"][0] == result["id"]


def test_invalid_or_protected_pdf_is_not_ingested(client):
    uploads = client.get("/api/documents?source=upload").json()
    invalid = upload_pdf(client, b"%PDF-1.7\nbad data", "invalid.pdf")
    protected = upload_pdf(client, pdf_bytes("DataCloud", password="teste"), "protected.pdf")
    assert invalid.status_code == protected.status_code == 422
    assert "senha" in protected.json()["detail"]
    assert client.get("/api/documents?source=upload").json() == uploads


def test_text_headings_and_json_fields_remain_searchable_as_sections():
    text = "CLÁUSULA 1 – Objeto\nNexora.\nCláusula 2 – Preço\nR$ 10."
    parsed = parse_upload("Contrato.txt", text.encode("utf-8"))
    assert parsed.sections == {"1 · CLÁUSULA 1": "CLÁUSULA 1 – Objeto\nNexora.",
                               "2 · Cláusula 2": "Cláusula 2 – Preço\nR$ 10."}
    structured = parse_upload("registros.json", '{"autor":"André","docs":["b"]}'.encode("utf-8"))
    assert structured.sections == {"1 · autor": '"André"', "2 · docs": '[\n  "b"\n]'}
