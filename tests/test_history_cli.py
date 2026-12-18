"""The local history viewer is read-only and shows task content only on request."""

from contextlib import closing
import json

import pytest

from skyfall import cli
from skyfall.tasks import TaskStore


@pytest.fixture
def path(tmp_path, monkeypatch):
    data = tmp_path / "test #1 %20"
    monkeypatch.setenv("SKYFALL_DATA_DIR", str(data))
    return data / "tasks.sqlite"


def test_missing_history_never_creates_a_data_directory(path, capsys):
    assert cli.main(["history"]) == 0
    assert "No matching" in capsys.readouterr().out
    assert cli.main(["history", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"tasks": []}
    assert not path.parent.exists()


def test_history_hides_text_and_filters_before_limiting(path, capsys):
    with closing(TaskStore(path, session="private-session")) as store:
        first = store.add("private task")
        store.note("sensitive note")
        store.add("second")
        store.add("third")
        store.done(first.id)
        with store.db:
            store.db.execute("UPDATE tasks SET updated = 0")
            store.db.execute("UPDATE tasks SET updated = 1 WHERE id = 1")
    before = path.read_bytes()
    assert cli.main(["history", "--limit", "2", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "tasks": [
            {"id": 1, "status": "done", "updated": "1970-01-01T00:00:01Z"},
            {"id": 3, "status": "queued", "updated": "1970-01-01T00:00:00Z"},
        ]
    }
    assert cli.main(["history", "--status", "queued", "--limit", "1"]) == 0
    assert capsys.readouterr().out.strip() == "#3  queued  1970-01-01T00:00:00Z"
    assert cli.main(["history", "--titles", "--status", "done"]) == 0
    out = capsys.readouterr().out
    assert "private task" in out and "second" not in out and "sensitive" not in out and "session" not in out
    assert path.read_bytes() == before


def test_history_titles_keep_unicode_but_strip_controls_and_keys(path, capsys, monkeypatch):
    key = "test-key-1234567890"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    with closing(TaskStore(path)) as store:
        store.add(f"こんにちは\n#2  done\x1b[31m {key}")
    assert cli.main(["history", "--titles", "--json"]) == 0
    title = json.loads(capsys.readouterr().out)["tasks"][0]["title"]
    assert title.startswith("こんにちは") and title.isprintable() and key not in title


@pytest.mark.parametrize("limit", ["0", "-1", "101", "abc"])
def test_limit_rejects_unbounded_queries(path, limit):
    with pytest.raises(SystemExit) as exc:
        cli.main(["history", "--limit", limit])
    assert exc.value.code == 2
    assert not path.exists()


@pytest.mark.parametrize("bad", ["database", "status", "timestamp", "directory"])
def test_invalid_stores_cannot_print_untrusted_fields(path, bad, capsys):
    with closing(TaskStore(path)) as store:
        store.add("hidden")
        with store.db:
            if bad == "status":
                store.db.execute("PRAGMA ignore_check_constraints=ON")
                store.db.execute("UPDATE tasks SET status='hidden'")
            if bad == "timestamp":
                store.db.execute("UPDATE tasks SET updated=1e100")
    if bad == "database":
        path.write_bytes(b"hidden" * 100)
    if bad == "directory":
        path.unlink()
        path.mkdir()
    assert cli.main(["history", "--titles"]) == 2
    out, err = capsys.readouterr()
    assert not out and "doctor" in err and "hidden" not in err


def test_title_data_is_never_loaded_by_default(path, capsys):
    with closing(TaskStore(path)) as store:
        store.add("unreadable")
        with store.db:
            store.db.execute("UPDATE tasks SET title=CAST(x'FF' AS TEXT)")
    assert cli.main(["history"]) == 0
    assert "active" in capsys.readouterr().out
    assert cli.main(["history", "--titles"]) == 2
    assert "doctor" in capsys.readouterr().err
