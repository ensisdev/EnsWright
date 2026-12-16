"""Local profile/history store and annotations; capture IDs update while recording."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time
import uuid
from .profile import validate
from .timeline import canonical, scrub


class ProfileStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / 'profiler.sqlite'
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY,name TEXT,created_ms REAL,body TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY,profile TEXT,created_ms REAL,body TEXT)')

    def put(self, profile):
        validate(profile)
        body = canonical(scrub(profile))
        if len(body.encode()) > 128 * 1024 * 1024:
            raise ValueError('Stored profile exceeds 128MiB')
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('INSERT OR REPLACE INTO profiles VALUES(?,?,?,?)', (profile['id'], profile['name'], time.time() * 1000, body))
        return profile['id']

    def get(self, ident):
        with closing(sqlite3.connect(self.db)) as db:
            row = db.execute('SELECT body FROM profiles WHERE id=?', (ident,)).fetchone()
        if not row:
            raise KeyError('Unknown profile: ' + ident)
        return validate(json.loads(row[0]))

    def list(self, limit=100):
        if not 1 <= limit <= 1000:
            raise ValueError('Invalid profile list limit')
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute('SELECT id,name,created_ms FROM profiles ORDER BY created_ms DESC LIMIT ?', (limit,)).fetchall()
        return [{'id': r[0], 'name': r[1], 'created_ms': r[2]} for r in rows]

    def annotate(self, ident, note):
        self.get(ident)
        if not isinstance(note, dict):
            raise ValueError('Annotation must be an object')
        body = canonical(scrub(note))
        if len(body) > 65536:
            raise ValueError('Annotation exceeds 64KiB')
        key = uuid.uuid4().hex
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('INSERT INTO notes VALUES(?,?,?,?)', (key, ident, time.time() * 1000, body))
        return key

    def notes(self, ident):
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute('SELECT id,created_ms,body FROM notes WHERE profile=? ORDER BY created_ms', (ident,)).fetchall()
        return [{**json.loads(r[2]), 'id': r[0], 'created_ms': r[1]} for r in rows]
