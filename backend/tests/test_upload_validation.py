"""Validação dos anexos de processo: formato confere antes da leitura e texto binário não entra na sala."""


def post(client, name, payload, content_type="text/plain"):
    return client.post("/api/processes", files={"file": (name, payload, content_type)})


def test_binary_disguised_as_text_is_rejected(app_client):
    response = post(app_client, "peca.txt", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00")
    assert response.status_code == 422
    assert "binário" in response.json()["detail"]


def test_pdf_without_header_is_rejected_before_reading(app_client):
    response = post(app_client, "peca.pdf", b"isto nao e um pdf " * 20, "application/pdf")
    assert response.status_code == 422
    assert "PDF válido" in response.json()["detail"]


def test_empty_file_is_rejected(app_client):
    response = post(app_client, "vazio.txt", b"")
    assert response.status_code == 422
    assert "vazio" in response.json()["detail"]


def test_cp1252_and_utf16_text_are_read_without_garbling(app_client):
    text = "Petição inicial. Ação de cobrança, art. 413 do Código Civil. Pedido de juros e correção."
    cp1252 = post(app_client, "cp1252.txt", text.encode("cp1252"))
    assert cp1252.status_code == 200
    # Mesmo texto em UTF-16 é a mesma peça (409); outro texto em UTF-16 entra normalmente.
    assert post(app_client, "igual.txt", text.encode("utf-16")).status_code == 409
    utf16 = post(app_client, "utf16.txt", (text + " Contestação.").encode("utf-16"))
    assert utf16.status_code == 200


def test_undecodable_text_is_rejected_with_clear_message(app_client):
    # Bytes 0x81 e 0x8D não existem em cp1252 nem em UTF-8 válido.
    response = post(app_client, "ruim.txt", b"Peticao \x81\x8d de cobranca " * 4)
    assert response.status_code == 422
    assert "Codificação" in response.json()["detail"]
