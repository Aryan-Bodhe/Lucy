import pytest

from lucy.cli import auth, app, doctor, dispatcher


class DummyAuthError(Exception):
    pass


class DummyOpenAI:
    """Stands in for the OpenAI client the key check builds; records the lookups."""

    instances = []

    def __init__(self, *, api_key, **kwargs):
        self.api_key = api_key
        self.retrieved = []
        self.models = self
        DummyOpenAI.instances.append(self)

    def retrieve(self, model_id):
        self.retrieved.append(model_id)
        return {"id": model_id}


@pytest.fixture(autouse=True)
def cli_test_defaults(monkeypatch):
    DummyOpenAI.instances = []
    monkeypatch.setattr(auth, "OpenAI", DummyOpenAI)
    monkeypatch.setattr(auth, "AuthenticationError", DummyAuthError)
    monkeypatch.setattr(doctor, "SUPPORTED_PROVIDERS", [("openai", "gpt-test")])
    monkeypatch.setattr(dispatcher, "run_app", lambda: None)
    monkeypatch.setattr(app, "run_agent", lambda prompt: ({"content": prompt, "metadata": {"usage": {"inputTokens": 1}}}, 1.0))
