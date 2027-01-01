"""Import opt-in DeepML Persona Genesis answers into a private PoI working store.

This bridge does not grant agent permissions, create a human identity, or promote
claims into PoI's governed long-term ledger. It uses only Python's stdlib.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import sqlite3
from pathlib import Path


class PersonaGenesisBridge:
    def __init__(self, private_dir: str | Path):
        root = Path(private_dir).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "persona_genesis.db")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("""CREATE TABLE IF NOT EXISTS answers (
            question_id TEXT PRIMARY KEY,
            domain TEXT NOT NULL,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            updated_utc TEXT NOT NULL
        )""")
        self.db.commit()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.db.close()

    def import_questionnaire(self, source: str | Path, *, consent: bool = False) -> dict:
        if not consent:
            raise PermissionError("Explicit consent is required for persona import")
        source = Path(source).expanduser().resolve()
        payload = json.loads(source.read_text(encoding="utf-8"))
        if payload.get("consent") is not True:
            raise PermissionError("Source questionnaire has no active consent")
        answers = payload.get("answers")
        if not isinstance(answers, dict):
            raise ValueError("Expected Persona Genesis answers mapping")
        questions_path = source.with_name("persona_questions.json")
        if not questions_path.is_file():
            raise FileNotFoundError("Place persona_questions.json beside the questionnaire")
        question_bank = json.loads(questions_path.read_text(encoding="utf-8"))
        questions = {q["id"]: q for q in question_bank}
        questions.update({q["id"]: q for q in payload.get("custom", [])})
        prepared = []
        for qid, entry in answers.items():
            if qid not in questions or not isinstance(entry, dict):
                raise ValueError(f"Unknown or invalid answer: {qid}")
            answer = entry.get("text")
            if not isinstance(answer, str) or len(answer) > 20000:
                raise ValueError(f"Invalid answer text: {qid}")
            q = questions[qid]
            if not isinstance(q.get("domain"), str) or not isinstance(q.get("question"), str):
                raise ValueError(f"Invalid question metadata: {qid}")
            digest = hashlib.sha256(json.dumps([qid, q["question"], answer], ensure_ascii=False).encode()).hexdigest()
            prepared.append((qid, q["domain"], q["question"], answer, digest,
                             datetime.datetime.now(datetime.timezone.utc).isoformat()))
        with self.db:
            self.db.executemany("""INSERT INTO answers VALUES (?,?,?,?,?,?)
                ON CONFLICT(question_id) DO UPDATE SET
                domain=excluded.domain, question=excluded.question,
                answer=excluded.answer, source_hash=excluded.source_hash,
                updated_utc=excluded.updated_utc""", prepared)
        return {"imported": len(prepared), "storage": "private SQLite working memory",
                "long_term_promoted": False, "identity_verified": False}

    def preferences(self, domain: str | None = None) -> list[dict]:
        if domain is None:
            rows = self.db.execute("SELECT question_id,domain,question,answer,source_hash FROM answers ORDER BY domain,question_id")
        else:
            rows = self.db.execute("SELECT question_id,domain,question,answer,source_hash FROM answers WHERE domain=? ORDER BY question_id", (domain,))
        return [dict(zip(("question_id", "domain", "question", "answer", "source_hash"), row)) for row in rows]

    def forget(self) -> int:
        with self.db:
            count = self.db.execute("SELECT COUNT(*) FROM answers").fetchone()[0]
            self.db.execute("DELETE FROM answers")
        return count
