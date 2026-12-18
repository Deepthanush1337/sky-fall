"""Encrypted workspace failures, using a temporary database and fake DPAPI."""

import sqlite3
import sys
from types import SimpleNamespace

import pytest

from skyfall.desktop.store import Store
from skyfall.types import DisplayGeometry


@pytest.fixture
def store(tmp_path, monkeypatch):
    crypto = SimpleNamespace(
        CryptProtectData=lambda data, *_: b"test:" + data,
        CryptUnprotectData=lambda data, *_: ("Skyfall", data.removeprefix(b"test:")),
    )
    monkeypatch.setitem(sys.modules, "win32crypt", crypto)
    return Store(tmp_path / "workspace.sqlite")


@pytest.fixture
def bar(store, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from skyfall.desktop import window

    app = window.QApplication.instance() or window.QApplication([])
    monkeypatch.setattr(window, "Store", lambda: store)
    monkeypatch.setattr(window.Workspace, "saved_settings_available", staticmethod(lambda: True))
    monkeypatch.setattr(window, "list_displays", lambda: [DisplayGeometry(1, 0, 0, 1280, 720, 1)])
    widget = window.Workspace()
    try:
        yield widget
    finally:
        widget.close()
        app.processEvents()


RULES = {"apps": "private", "regions": "10,20,40,40", "scan": True}


def test_store_distinguishes_missing_from_unreadable_rules(store):
    assert store.read("privacy") == []
    assert not store.path.exists()
    store.path.mkdir()
    with pytest.raises(sqlite3.Error):
        store.read("privacy")
    store.path.rmdir()
    store.path.touch()
    with pytest.raises(sqlite3.Error, match="no such table"):
        store.read("privacy")


def test_rule_replacement_rolls_back_after_database_failure(store):
    store.add("privacy", RULES, replace=True)
    store.add("routine", {"name": "test"})
    with store.db() as db:
        db.execute("CREATE TRIGGER fail BEFORE INSERT ON saved BEGIN SELECT RAISE(ABORT, 'full'); END")
    with pytest.raises(sqlite3.Error, match="full"):
        store.add("privacy", dict(RULES, apps="other"), replace=True)
    assert store.read("privacy") == [RULES]
    assert store.read("routine") == [{"name": "test"}]


def test_unreadable_routine_does_not_disable_filters(store, request):
    store.add("privacy", RULES)
    store.add("routine", {})
    bar = request.getfixturevalue("bar")
    assert bar.privacy_policy() == {
        "SKYFALL_NEVER_SHARE": "private",
        "SKYFALL_REDACT_RECTS": "10,20,40,40",
        "SKYFALL_SCAN_TEXT": "1",
    }
    assert "routines" in bar.details.toPlainText()


@pytest.mark.parametrize("bad", [None, {}, dict(RULES, scan="false"), dict(RULES, regions="bad")])
def test_bad_rules_block_real_runs_and_recording_until_explicit_recovery(store, request, bad, monkeypatch):
    from skyfall.desktop import native

    store.add("privacy", bad)
    bar = request.getfixturevalue("bar")
    from skyfall.desktop import window

    monkeypatch.setattr(window, "Session", lambda *a, **kw: pytest.fail("started a real run"))
    bar.editor.setPlainText("Test")
    bar.submit()
    assert "Sharing is paused" in bar.log.toPlainText()
    bar.target.addItem("Test", native.App(101, 1, "Test"))
    bar.target.setCurrentIndex(1)
    monkeypatch.setattr(window.QInputDialog, "getText", lambda *a: pytest.fail("started recording"))
    bar.teach()
    assert "Sharing is paused" in bar.details.toPlainText()
    bar.save_privacy()
    with pytest.raises(ValueError, match="paused"):
        bar.privacy_policy()
    bar.never_share.setText("private")
    bar.save_privacy()
    assert bar.privacy_policy() == {"SKYFALL_NEVER_SHARE": "private"}
    assert store.read("privacy") == [dict(RULES, regions="", scan=False)]


def test_failed_clear_retains_rules_in_memory_and_on_disk(bar, store, monkeypatch):
    bar.never_share.setText("private")
    bar.save_privacy()

    def fail(*args):
        raise OSError("cannot write")

    with monkeypatch.context() as m:
        m.setattr(store, "clear", fail)
        bar.save_privacy(clear=True)
        assert "Could not update" in bar.privacy_notice.text()
        assert bar.privacy_policy() == {"SKYFALL_NEVER_SHARE": "private"}
        assert store.read("privacy")[0]["apps"] == "private"
    bar.save_privacy(clear=True)
    assert not bar.privacy_policy() and not store.read("privacy")


def test_opt_out_in_another_workspace_prevents_stale_history_writes(store, bar):
    bar.remember.setChecked(True)
    bar.session = SimpleNamespace(cfg=SimpleNamespace(provider="ollama:example"))
    bar.save_task("first")
    assert store.read("history")[0][1] == "first"
    other = Store(store.path)
    other.clear("remember", "history")
    bar.save_task("only in memory")
    assert not bar.remember.isChecked()
    assert not store.read("history")
    assert bar.records[0][1] == "only in memory"
    assert "turned off" in bar.history_notice.text()


@pytest.mark.parametrize("value", [False, 1, "false", {}, None])
def test_only_explicit_true_enables_saving(store, request, value):
    store.add("remember", value)
    bar = request.getfixturevalue("bar")
    assert not bar.remember.isChecked()
    assert not store.add("history", ["name", "text", "log", "spec"])
    assert not store.read("history")


def test_restoring_history_does_not_rewrite_the_preference(store, request):
    store.add("remember", True)
    store.add("history", ["name", "sample", "log", "spec"])
    before = store.path.read_bytes()
    bar = request.getfixturevalue("bar")
    assert bar.remember.isChecked() and bar.records == [("name", "sample", "log", "spec")]
    assert store.path.read_bytes() == before
    bar.clear()
    assert not bar.records and not store.read("history")
    assert store.read("remember") == [True]


def test_opt_out_rolls_back_a_partial_delete_and_clear_retries(store, bar):
    bar.remember.setChecked(True)
    store.add("history", ["name", "sample", "log", "spec"])
    store.add("privacy", RULES)
    with store.db() as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE DELETE ON saved WHEN OLD.kind='history' "
            "BEGIN SELECT RAISE(ABORT, 'blocked'); END"
        )
    bar.remember.setChecked(False)
    assert not bar.remember.isChecked() and "restart" in bar.history_notice.text()
    assert store.read("remember") == [True] and len(store.read("history")) == 1
    bar.clear()
    assert "may remain" in bar.history_notice.text()
    with store.db() as db:
        db.execute("DROP TRIGGER fail")
    bar.clear()
    assert not bar.history_notice.text()
    assert not store.read("history") and not store.read("remember")
    assert store.read("privacy") == [RULES]


def test_bad_history_does_not_turn_on_persistence_or_prevent_recovery(store, request):
    store.add("remember", True)
    store.add("history", ["malformed"])
    bar = request.getfixturevalue("bar")
    assert not bar.records and not bar.remember.isChecked()
    assert "Could not read" in bar.history_notice.text()
    bar.clear()
    assert not store.read("history") and not store.read("remember")


def test_failed_opt_in_restores_unchecked_state(store, bar, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("cannot write")

    monkeypatch.setattr(store, "add", fail)
    bar.remember.setChecked(True)
    assert not bar.remember.isChecked() and not store.read("remember")
    assert "Could not enable" in bar.history_notice.text()
