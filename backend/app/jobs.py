"""Tarefas em segundo plano para análises longas (várias chamadas ao modelo, com até 60 s cada).

A requisição responde com o identificador do job, e o resultado sai por `GET /api/jobs/{id}` ou pelo fluxo
SSE `GET /api/jobs/{id}/events`. A chave do job é o hash da entrada (tipo, peça e versão do prompt): uma
análise repetida devolve o resultado gravado, sem nova chamada ao modelo.

Os jobs rodam em threads do processo da API. Uma fila distribuída (Arq, RQ ou Celery, com Redis) é o passo
seguinte para implantação com várias réplicas; a interface HTTP não muda.
"""
import hashlib
import json
import threading
import time

from .store import today

FINAL = ("concluída", "erro")
# Job "em andamento" há mais tempo que isso foi abandonado (a thread morreu com o processo).
STALE_AFTER = 900
INTERRUPTED = "Tarefa interrompida pelo reinício do servidor. Execute de novo."


def keeps(job, now=None):
    """Concluído, ou em andamento e recente: não se refaz. Erro e job abandonado se refazem."""
    if job["status"] == "concluída":
        return True
    now = time.time() if now is None else now
    return job["status"] == "em andamento" and now - job.get("started", 0) <= STALE_AFTER


def cache_key(kind, *parts):
    return hashlib.sha256("|".join([kind, *map(str, parts)]).encode()).hexdigest()


def job_id(key):
    return "JOB-" + key[:24]


class Jobs:
    def __init__(self, session):
        """`session(write)` é o gerenciador de sessão da aplicação."""
        self.session = session

    def get(self, id):
        with self.session() as s:
            return s.get("jobs", id)

    def recover(self):
        """Chamado na subida do servidor: job em andamento de um processo anterior nunca termina, então vira erro."""
        with self.session(True) as s:
            for job in s.all("jobs"):
                if job["status"] == "em andamento":
                    s.put("jobs", job["id"], **{**{k: v for k, v in job.items() if k != "id"},
                                                "status": "erro", "stage": "erro", "error": INTERRUPTED})

    def submit(self, kind, key, owner, work):
        """Inicia `work(report)` em uma thread e devolve o job. Se o mesmo job já existe concluído ou em andamento
        e recente, devolve o existente; abandonado ou com erro, roda de novo. `report(stage)` grava o andamento."""
        id = job_id(key)
        with self.session(True) as s:
            current = s.get("jobs", id)
            if current and keeps(current):
                return current
            record = {"kind": kind, "key": key, "owner": owner, "status": "em andamento", "stage": "na fila",
                      "result": None, "error": None, "date": today(), "started": time.time()}
            s.put("jobs", id, **record)
        threading.Thread(target=self._run, args=(id, work), daemon=True).start()
        return self.get(id)

    def _update(self, id, **changes):
        with self.session(True) as s:
            current = s.get("jobs", id)
            s.put("jobs", id, **{**{k: v for k, v in current.items() if k != "id"}, **changes})

    def _run(self, id, work):
        def report(stage):
            self._update(id, stage=stage)
        try:
            result = work(report)
            self._update(id, status="concluída", stage="concluída", result=result, error=None)
        except Exception as error:  # a falha fica no job; a API continua atendendo
            self._update(id, status="erro", stage="erro", error=f"{type(error).__name__}: {error}")

    def events(self, id, interval=0.5, timeout=300):
        """Eventos SSE com o andamento do job, até a conclusão ou o tempo limite."""
        started = time.time()
        last = None
        while True:
            job = self.get(id)
            if job is None:
                yield f"event: erro\ndata: {json.dumps({'detail': 'Job desconhecido.'})}\n\n"
                return
            view = {k: job.get(k) for k in ("id", "kind", "status", "stage", "error")}
            if view != last:
                yield f"event: status\ndata: {json.dumps(view, ensure_ascii=False)}\n\n"
                last = view
            if job["status"] in FINAL or time.time() - started > timeout:
                yield f"event: fim\ndata: {json.dumps({'status': job['status']}, ensure_ascii=False)}\n\n"
                return
            time.sleep(interval)
