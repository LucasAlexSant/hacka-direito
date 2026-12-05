import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend.app import auth
from backend.app.main import create_app


@pytest.fixture(autouse=True)
def lexgraph_env(monkeypatch):
    """Ambiente fixo para os testes: data do cenário, segredo de sessão, provedores aprovados e sem acervo.
    Testes de governança sobrescrevem o que precisarem."""
    monkeypatch.setenv("LEXGRAPH_DATE", "2026-12-05")
    monkeypatch.setenv("LEXGRAPH_AUTH_SECRET", "segredo-de-teste")
    monkeypatch.setenv("LEXGRAPH_DEMO_LOGIN", "1")
    monkeypatch.setenv("LEXGRAPH_APPROVED_PROVIDERS", "neuralake,typesafe,datajud,webhook")
    monkeypatch.setenv("LEXGRAPH_WEBHOOK_URL", "")
    monkeypatch.setenv("DATAJUD_API_KEY", "")
    monkeypatch.setenv("LEXGRAPH_CORPUS", "")
    # Chaves reais do .env do desenvolvedor não podem gerar tráfego de rede nos testes.
    monkeypatch.setenv("NEURALAKE_API_KEY", "")
    monkeypatch.setenv("TYPESAFE_API_KEY", "")
    monkeypatch.setenv("LEXGRAPH_LOCAL_LLM_URL", "")


def token(actor="mariana"):
    return {"Authorization": "Bearer " + auth.issue(actor)}


@pytest.fixture
def app_client(tmp_path):
    """Cliente sobre banco temporário, autenticado como Mariana Costa."""
    with TestClient(create_app(create_engine(f"sqlite:///{tmp_path / 'platform.sqlite'}"))) as test:
        test.headers.update(token("mariana"))
        yield test
