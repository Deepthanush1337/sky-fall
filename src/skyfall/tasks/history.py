"""Read the standalone runner's saved tasks without starting a session."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

from ..datadir import TASKS_FILE
from ..redact import redact
from . import check_schema

STATUSES = ("active", "queued", "done")


def _limit(value: str) -> int:
    limit = int(value)
    if not 1 <= limit <= 100:
        raise argparse.ArgumentTypeError("choose a limit between 1 and 100")
    return limit


def add_parser(sub) -> None:
    parser = sub.add_parser("history", help="inspect saved CLI tasks locally without showing their text by default")
    parser.add_argument("--config", help="TOML config path")
    parser.add_argument("--status", choices=STATUSES, help="only include tasks with this status")
    parser.add_argument("--limit", type=_limit, default=10, help="latest tasks to show, from 1 to 100 (default 10)")
    parser.add_argument("--titles", action="store_true", help="include potentially sensitive task titles")
    parser.add_argument("--json", action="store_true", help="print a JSON object for scripts")
    parser.set_defaults(func=run)


def _rows(path: Path, status: str | None, limit: int, titles: bool) -> list[dict]:
    try:
        path.stat()
    except FileNotFoundError:
        return []
    if not path.is_file():
        raise ValueError("not a regular file")

    # Keep task content out of the result set unless the caller requests it.
    fields = "id, status, updated, title" if titles else "id, status, updated, NULL"
    sql = f"SELECT {fields} FROM tasks WHERE (? IS NULL OR status = ?) ORDER BY updated DESC, id DESC LIMIT ?"
    with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=0.5)) as db:
        check_schema(db)
        tasks = []
        for key, state, updated, title in db.execute(sql, (status, status, limit)):
            if type(key) is not int or state not in STATUSES or not isinstance(updated, (float, int)):
                raise ValueError("invalid task")
            when = datetime.fromtimestamp(updated, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            item = {"id": key, "status": state, "updated": when}
            if titles:
                if not isinstance(title, str):
                    raise ValueError("invalid title")
                # A title can originate from a model. Keep controls out of terminal output.
                item["title"] = "".join(c if c.isprintable() else " " for c in redact(title))
            tasks.append(item)
        return tasks


def run(args) -> int:
    from ..config import load_config

    cfg = load_config(args.config)
    try:
        path = Path(cfg.data_dir).expanduser() / TASKS_FILE
        tasks = _rows(path, args.status, args.limit, args.titles)
    except (OSError, OverflowError, RuntimeError, ValueError, sqlite3.Error):
        print("Could not read task history. Run skyfall doctor to check the local database.", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"tasks": tasks}))
    elif not tasks:
        print("No matching saved CLI tasks.")
    else:
        for row in tasks:
            title = f"  {row['title']}" if args.titles else ""
            print(f"#{row['id']}  {row['status']:<6}  {row['updated']}{title}")
    return 0
