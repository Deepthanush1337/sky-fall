"""Opt-in Windows history. Secrets use Credential Manager and rows use DPAPI."""

from contextlib import closing, contextmanager
from dataclasses import fields
import json
from pathlib import Path
import sqlite3
import sys
import hashlib

from ..config import Config, load_config


def key_name(cfg, vendor):
    endpoint = cfg.base_url(vendor)
    return "Skyfall/" + vendor + "/" + hashlib.sha256(endpoint.encode()).hexdigest()[:24]


def save_key(cfg, vendor, key):
    import win32cred

    name = key_name(cfg, vendor)
    if not key:
        win32cred.CredDelete(name, win32cred.CRED_TYPE_GENERIC, 0)
        return
    win32cred.CredWrite(
        dict(
            Type=win32cred.CRED_TYPE_GENERIC,
            TargetName=name,
            UserName=vendor,
            CredentialBlob=key.encode("utf-8"),
            Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE,
        ),
        0,
    )


class DesktopConfig(Config):
    def api_key(self, vendor):
        if sys.platform == "win32":
            import win32cred
            import pywintypes

            try:
                data = win32cred.CredRead(key_name(self, vendor), win32cred.CRED_TYPE_GENERIC, 0)
                return data["CredentialBlob"].decode("utf-8")
            except pywintypes.error as e:
                if e.winerror != 1168:
                    raise
        return super().api_key(vendor)


def configuration():
    cfg = load_config()
    return DesktopConfig(**{f.name: getattr(cfg, f.name) for f in fields(cfg)})


def _decrypt(payload):
    import win32crypt

    return json.loads(win32crypt.CryptUnprotectData(payload, None, None, None, 1)[1])


class Store:
    def __init__(self, path=None):
        self.path = path or Path.home() / ".skyfall" / "workspace.sqlite"

    def exists(self):
        # Missing storage is normal on first launch. Access errors must reach
        # the caller so unavailable privacy rules never look like empty rules.
        try:
            self.path.stat()
        except FileNotFoundError:
            return False
        return True

    @contextmanager
    def db(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        new = not self.exists()
        with closing(sqlite3.connect(self.path)) as db, db:
            if new:
                db.execute("CREATE TABLE IF NOT EXISTS saved(id INTEGER PRIMARY KEY, kind TEXT, body BLOB)")
            yield db

    def add(self, kind, entry, *, replace=False):
        import win32crypt

        payload = win32crypt.CryptProtectData(json.dumps(entry).encode(), "Skyfall", None, None, None, 1)
        with self.db() as db:
            if kind == "history":
                # Another workspace may have revoked persistence while a task ran.
                # Serialize the consent check with that change and the insert.
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT body FROM saved WHERE kind='remember' ORDER BY id DESC LIMIT 1").fetchone()
                if row is None or _decrypt(row[0]) is not True:
                    return False
            if replace:
                db.execute("DELETE FROM saved WHERE kind=?", (kind,))
            db.execute("INSERT INTO saved(kind,body) VALUES (?,?)", (kind, payload))
            db.execute(
                "DELETE FROM saved WHERE kind=? AND id NOT IN (SELECT id FROM saved WHERE kind=? ORDER BY id DESC LIMIT 20)",
                (kind, kind),
            )
        return True

    def read(self, kind):
        if not self.exists():
            return []
        with self.db() as db:
            rows = db.execute("SELECT body FROM saved WHERE kind=? ORDER BY id DESC", (kind,))
            return [_decrypt(r[0]) for r in rows]

    def clear(self, kind, *others):
        if self.exists():
            with self.db() as db:
                db.executemany("DELETE FROM saved WHERE kind=?", [(k,) for k in (kind, *others)])
