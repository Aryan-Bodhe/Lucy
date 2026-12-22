from types import SimpleNamespace

from lucy.ui import auth


class DummyConsole:
    def __init__(self):
        self.print_calls = []

    def print(self, *args, **kwargs):
        self.print_calls.append((args, kwargs))


def test_render_logout_flow_when_no_key(monkeypatch):
    console = DummyConsole()
    ui = auth.AuthUI(console)
    monkeypatch.setattr(auth.keyring, "get_password", lambda app_name, provider: None)
    monkeypatch.setattr(auth, "Panel", SimpleNamespace(fit=lambda msg, **kwargs: msg))

    ui.render_logout_flow()

    assert any("already logged out" in str(args[0]) for args, _ in console.print_calls if args)


def test_render_logout_flow_deletes_existing_key(monkeypatch):
    console = DummyConsole()
    ui = auth.AuthUI(console)
    deleted = []
    monkeypatch.setattr(auth.keyring, "get_password", lambda app_name, provider: "sk-test")
    monkeypatch.setattr(auth.keyring, "delete_password", lambda app_name, provider: deleted.append((app_name, provider)))
    monkeypatch.setattr(auth, "Panel", SimpleNamespace(fit=lambda msg, **kwargs: msg))

    ui.render_logout_flow()

    assert deleted == [(auth.APP_NAME, auth.MODEL_PROVIDER)]
    assert any("Successfully logged out" in str(args[0]) for args, _ in console.print_calls if args)


KEY = "sk-proj-" + "x" * 40 + "a1b2"


def _login(monkeypatch, pastes, valid):
    """Runs `lucy login` with these pastes; `valid(key)` stands in for OpenAI's check."""
    from rich.console import Console

    console = Console(record=True, width=160, force_terminal=False)
    pasted = iter(pastes)
    checked, stored = [], []
    monkeypatch.setattr(auth.Confirm, "ask", lambda *args, **kwargs: True)
    monkeypatch.setattr(auth, "getpass", lambda prompt: next(pasted))

    def fake_validate(api_key, provider, model_id):
        checked.append(api_key)
        return valid(api_key)

    monkeypatch.setattr(auth, "validate_api_key", fake_validate)
    monkeypatch.setattr(auth.keyring, "set_password", lambda app, provider, key: stored.append((app, provider, key)))

    auth.AuthUI(console).render_login_flow()
    return console.export_text(), checked, stored


def test_login_stores_a_key_once_openai_accepts_it(monkeypatch):
    text, checked, stored = _login(monkeypatch, [KEY], valid=lambda key: True)

    assert checked == [KEY]
    assert stored == [(auth.APP_NAME, auth.MODEL_PROVIDER, KEY)]
    assert "Got sk-…a1b2" in text
    assert "Setup complete" in text


def test_login_asks_again_when_openai_rejects_the_key_and_stores_only_the_good_one(monkeypatch):
    bad = "sk-proj-" + "y" * 40 + "zzzz"
    text, checked, stored = _login(monkeypatch, [bad, KEY], valid=lambda key: key == KEY)

    assert checked == [bad, KEY]
    assert stored == [(auth.APP_NAME, auth.MODEL_PROVIDER, KEY)]
    assert "didn't accept that key" in text


def test_login_never_shows_the_full_key(monkeypatch):
    text, _, _ = _login(monkeypatch, [KEY], valid=lambda key: True)

    assert KEY not in text
    assert "x" * 8 not in text


def test_login_stores_nothing_when_openai_cant_be_reached(monkeypatch):
    def offline(key):
        raise ConnectionError("offline")

    text, _, stored = _login(monkeypatch, [KEY], valid=offline)

    assert stored == []
    assert "Couldn't reach OpenAI" in text
