"""Tarefas em segundo plano (falha e fluxo SSE) e leitura de PDF isolada da API (recusa e tempo limite)."""
import time

from backend.app import consistency, processes


def wait_job(client, job_id, limit=10.0):
    started = time.time()
    while time.time() - started < limit:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("concluída", "erro"):
            return job
        time.sleep(0.05)
    raise AssertionError("A tarefa não terminou no tempo previsto.")


def test_failed_job_keeps_the_error_and_streams_the_end(app_client, monkeypatch):
    monkeypatch.setenv("NEURALAKE_API_KEY", "test-key")

    def boom(*args, **kwargs):
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(consistency, "run", boom)
    item = app_client.post("/api/processes/sample").json()
    accepted = app_client.post(f"/api/processes/{item['id']}/consistency")
    assert accepted.status_code == 202, accepted.text
    job = wait_job(app_client, accepted.json()["id"])
    assert job["status"] == "erro" and "falha simulada" in job["error"]
    stream = app_client.get(f"/api/jobs/{job['id']}/events").text
    assert "event: fim" in stream and '"status": "erro"' in stream


def test_unknown_job_is_404_for_status_and_stream(app_client):
    assert app_client.get("/api/jobs/JOB-inexistente").status_code == 404
    assert app_client.get("/api/jobs/JOB-inexistente/events").status_code == 404


def test_invalid_pdf_is_refused_with_a_reason(app_client):
    # PDF entra pela anexação de peças do processo; o documento de contrato aceita só TXT, Markdown e JSON.
    response = app_client.post("/api/processes", files={"file": ("peca.pdf", b"isto nao e um pdf", "application/pdf")})
    assert response.status_code == 422 and "Não foi possível ler o PDF" in response.json()["detail"]


def test_pdf_reading_has_a_time_limit_outside_the_api_process(app_client, monkeypatch, tmp_path):
    # O leitor roda em processo filho: um leitor que trava não prende a API, que recusa o arquivo.
    slow = tmp_path / "leitor_lento.py"
    slow.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    monkeypatch.setattr(processes, "WORKER", slow)
    monkeypatch.setattr(processes, "PDF_TIMEOUT", 1)
    started = time.time()
    response = app_client.post("/api/processes", files={"file": ("peca.pdf", b"%PDF-1.4 vazio", "application/pdf")})
    assert response.status_code == 422 and "tempo limite" in response.json()["detail"]
    assert time.time() - started < 15
    assert app_client.get("/api/health").status_code == 200
