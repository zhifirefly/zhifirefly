# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from time import time_ns

from .protocol import Plan


def scene_scope(filepath, scene_name):
    path = os.path.normcase(os.path.realpath(filepath)) if filepath else ""
    return json.dumps([path, scene_name], ensure_ascii=False)


class HistoryStore:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.2)) as database, database:
            database.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY, scope TEXT NOT NULL,
                    title TEXT NOT NULL, accessed INTEGER NOT NULL
                )
            """)
            database.execute("""
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL,
                    prompt TEXT NOT NULL, reply TEXT NOT NULL, actions TEXT NOT NULL
                )
            """)
            database.execute("CREATE INDEX IF NOT EXISTS history_scope ON conversations(scope, accessed)")
            database.execute("CREATE INDEX IF NOT EXISTS turn_conversation ON turns(conversation_id, id)")
            yield database

    def list_threads(self, scope):
        if not self.path.is_file():
            return []
        with self._connect() as database:
            return database.execute(
                "SELECT id, title FROM conversations WHERE scope = ? ORDER BY accessed DESC, id DESC", (scope,),
            ).fetchall()

    def load(self, scope, thread_id=None):
        if thread_id is None and not self.path.is_file():
            return None, []
        with self._connect() as database:
            if thread_id is None:
                latest = database.execute(
                    "SELECT id FROM conversations WHERE scope = ? ORDER BY accessed DESC, id DESC LIMIT 1", (scope,),
                ).fetchone()
                if latest is None:
                    return None, []
                thread_id = latest[0]
            elif database.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND scope = ?", (thread_id, scope),
            ).fetchone() is None:
                raise ValueError("The selected conversation is unavailable for this scene.")
            rows = database.execute(
                "SELECT prompt, reply, actions FROM turns WHERE conversation_id = ? ORDER BY id", (thread_id,),
            ).fetchall()
        return thread_id, [(prompt, Plan(reply, json.loads(actions))) for prompt, reply, actions in rows]

    def select(self, scope, thread_id):
        result = self.load(scope, thread_id)
        with self._connect() as database:
            database.execute("UPDATE conversations SET accessed = ? WHERE id = ?", (time_ns(), thread_id))
        return result

    def append(self, scope, thread_id, turns):
        now = time_ns()
        with self._connect() as database:
            if thread_id is None:
                title = " ".join(turns[0][0].split())[:72]
                thread_id = database.execute(
                    "INSERT INTO conversations(scope, title, accessed) VALUES (?, ?, ?)", (scope, title, now),
                ).lastrowid
            else:
                updated = database.execute(
                    "UPDATE conversations SET accessed = ? WHERE id = ? AND scope = ?", (now, thread_id, scope),
                )
                if updated.rowcount != 1:
                    raise ValueError("The selected conversation is unavailable for this scene.")
            database.executemany(
                "INSERT INTO turns(conversation_id, prompt, reply, actions) VALUES (?, ?, ?, ?)",
                [(thread_id, prompt, plan.reply, json.dumps(plan.actions, ensure_ascii=False)) for prompt, plan in turns],
            )
        return thread_id

    def relocate(self, thread_id, old_scope, new_scope):
        if not self.path.is_file():
            return thread_id
        old_path = json.loads(old_scope)[0]
        with self._connect() as database:
            if not old_path or old_path == json.loads(new_scope)[0]:
                database.execute(
                    "UPDATE conversations SET scope = ? WHERE scope = ?", (new_scope, old_scope),
                )
                return thread_id
            if thread_id is None:
                return None
            copied = database.execute(
                """
                INSERT INTO conversations(scope, title, accessed)
                SELECT ?, title, ? FROM conversations WHERE id = ? AND scope = ?
                """,
                (new_scope, time_ns(), thread_id, old_scope),
            )
            if copied.rowcount == 1:
                new_id = copied.lastrowid
                database.execute(
                    """
                    INSERT INTO turns(conversation_id, prompt, reply, actions)
                    SELECT ?, prompt, reply, actions FROM turns WHERE conversation_id = ? ORDER BY id
                    """,
                    (new_id, thread_id),
                )
                return new_id
        raise ValueError("The selected conversation is unavailable for this scene.")
