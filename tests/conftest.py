import keyring
import pytest
from keyring.errors import PasswordDeleteError

from lucy import user_config


@pytest.fixture(autouse=True)
def _isolated_tracing_settings(monkeypatch, tmp_path):
    """Keep every test away from the developer's real settings.

    The config file points into tmp_path (defaults until a test writes it) and
    LUCY_TRACING is cleared, so tracing is off unless a test turns it on.
    """
    monkeypatch.delenv("LUCY_TRACING", raising=False)
    monkeypatch.setattr(user_config, "CONFIG_FILE", tmp_path / "config" / "config.toml")


@pytest.fixture(autouse=True)
def fake_keyring(monkeypatch):
    """In-memory keyring: no test may read or write the real credential store.

    Tests that need specific keyring behaviour can still patch over this.
    Returns the backing dict, keyed by (service, username).
    """
    store = {}

    def get_password(service, username):
        return store.get((service, username))

    def set_password(service, username, password):
        store[(service, username)] = password

    def delete_password(service, username):
        if (service, username) not in store:
            raise PasswordDeleteError("not found")
        del store[(service, username)]

    monkeypatch.setattr(keyring, "get_password", get_password)
    monkeypatch.setattr(keyring, "set_password", set_password)
    monkeypatch.setattr(keyring, "delete_password", delete_password)
    return store
