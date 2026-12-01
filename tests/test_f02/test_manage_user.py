from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src import manage_user


def prepare_cli(monkeypatch, passwords):
    store = Mock()
    store.find_user_by_email.return_value = SimpleNamespace(id="user_fixture")
    monkeypatch.setattr(manage_user, "get_settings", lambda: SimpleNamespace(database_url="postgresql://localhost/test"))
    monkeypatch.setattr(manage_user, "migrate", Mock())
    monkeypatch.setattr(manage_user, "PostgresApplicationStore", Mock(return_value=store))
    getpass = Mock(side_effect=passwords)
    monkeypatch.setattr(manage_user, "getpass", getpass)
    return store, getpass


def test_change_password_prompts_and_records_target(monkeypatch, capsys):
    store, getpass = prepare_cli(monkeypatch, ["synthetic-new-pass"] * 2)
    manage_user.main(["change-password", "--email", "admin@example.test"])
    user_id, password, event = store.change_password.call_args.args
    assert getpass.call_count == 2
    assert user_id == event.target_id == "user_fixture"
    assert password == "synthetic-new-pass"
    assert event.action == "user.change_password"
    assert password not in capsys.readouterr().out


def test_change_password_mismatch_does_not_write(monkeypatch):
    store, _ = prepare_cli(monkeypatch, ["synthetic-new-pass", "synthetic-other-pass"])
    with pytest.raises(SystemExit) as exc:
        manage_user.main(["change-password", "--email", "admin@example.test"])
    assert exc.value.code == 2
    store.change_password.assert_not_called()
