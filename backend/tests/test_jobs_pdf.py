"""Tarefas em segundo plano (falha e fluxo SSE) e leitura de PDF isolada da API (recusa e tempo limite)."""
import time
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth, consistency, processes
from backend.app.jobs import Jobs, cache_key, job_id
from backend.app.main import create_app
from backend.app.store import Store, metadata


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
    # Sem o cabeçalho %PDF- a recusa sai antes de gastar o processo filho de leitura.
    response = app_client.post("/api/processes", files={"file": ("peca.pdf", b"isto nao e um pdf", "application/pdf")})
    assert response.status_code == 422 and "não é um PDF válido" in response.json()["detail"]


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


def record(**changes):
    return {"kind": "teste", "key": "k", "owner": "mariana", "status": "em andamento", "stage": "lendo",
            "result": None, "error": None, "date": "2026-12-05", "started": time.time(), **changes}


def test_job_em_andamento_vira_erro_no_reinicio(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'reinicio.sqlite'}")
    metadata.create_all(engine)
    with engine.begin() as conn:
        Store(conn).put("jobs", "JOB-travado", **record())
    with TestClient(create_app(engine)) as client:
        client.headers.update({"Authorization": "Bearer " + auth.issue("mariana")})
        job = client.get("/api/jobs/JOB-travado").json()
    assert job["status"] == "erro" and job["stage"] == "erro"
    assert job["error"] == "Tarefa interrompida pelo reinício do servidor. Execute de novo."


def test_job_abandonado_roda_de_novo(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'abandono.sqlite'}", connect_args={"check_same_thread": False})
    metadata.create_all(engine)

    @contextmanager
    def session(write=False):
        with engine.begin() as conn:
            yield Store(conn)

    key = cache_key("teste", "entrada")
    with engine.begin() as conn:
        Store(conn).put("jobs", job_id(key), **record(key=key, started=time.time() - 2000))
    runs = []

    def work(report):
        runs.append(report)
        return {"ok": True}

    jobs = Jobs(session)
    jobs.submit("teste", key, "mariana", work)
    started = time.time()
    while time.time() - started < 10 and jobs.get(job_id(key))["status"] != "concluída":
        time.sleep(0.05)
    assert len(runs) == 1 and jobs.get(job_id(key))["status"] == "concluída"
