"""An unavailable history table must not leave a partly applied task change."""

from contextlib import closing
import sqlite3

import pytest

from skyfall.tasks import TaskStore


@pytest.mark.parametrize("change", ["add", "activate", "done"])
def test_history_failure_rolls_back_entire_change(tmp_path, change):
    path = tmp_path / "tasks.sqlite"
    with closing(TaskStore(path)) as store:
        active = store.add("first")
        queued = store.add("second")
        store.db.execute("CREATE TRIGGER fail BEFORE INSERT ON history BEGIN SELECT RAISE(ABORT, 'full'); END")
        with pytest.raises(sqlite3.IntegrityError, match="full"):
            if change == "add":
                store.add("third", activate=True)
            elif change == "activate":
                store.activate(queued.id)
            else:
                store.done(active.id)
        assert not store.db.in_transaction
        assert store.list() == [active, queued]
        store.note("after failure")
    with closing(TaskStore(path)) as reader:
        assert reader.list() == [active, queued]
        assert reader.notes(active.id) == ["after failure"]
        assert reader.db.execute("SELECT count(*) FROM history").fetchone() == (2,)


def test_failed_activation_never_deactivates_the_previous_task():
    with closing(TaskStore()) as store:
        first = store.add("keep me")
        second = store.add("waiting")
        store.db.execute(
            "CREATE TRIGGER fail BEFORE UPDATE ON tasks WHEN NEW.status='active' "
            "BEGIN SELECT RAISE(ABORT, 'blocked'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="blocked"):
            store.activate(second.id)
        assert not store.db.in_transaction
        assert store.active() == first


def test_note_failure_does_not_hold_a_database_lock(tmp_path):
    path = tmp_path / "tasks.sqlite"
    with closing(TaskStore(path)) as store:
        store.db.execute("CREATE TRIGGER fail BEFORE INSERT ON notes BEGIN SELECT RAISE(ABORT, 'full'); END")
        with pytest.raises(sqlite3.IntegrityError, match="full"):
            store.note("do not save")
        assert not store.db.in_transaction
        with closing(TaskStore(path)) as other:
            assert other.add("another job").status == "active"
