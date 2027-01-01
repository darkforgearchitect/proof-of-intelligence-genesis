"""Ranked full-text search over an append-only SQLite table (FTS5, BM25).

The index stores no text of its own: it points at rows of the source table and a trigger adds
each new row in the same transaction. It is derived data, outside any hash chain, so a wrong
index can only affect which rows are found, never what they say.
"""
from __future__ import annotations
import re
import sqlite3

WORD = re.compile(r'\w+')
MAX_TERMS = 32
# Too common to tell one memory from another. Ignored unless the question has nothing else.
COMMON = frozenset('a about an and are as at be been but by can could did do does for from had has have how i if in is it its me my of on or our should so than that the their them then there these they this to us was we were what when where which who why will with would you your'.split())


def ensure_index(db, table, body):
    """Create and fill `<table>_text` over (subject, body) once. Names are trusted constants."""
    index = table + '_text'
    def exists():
        return db.execute('SELECT 1 FROM sqlite_master WHERE name=?', (index,)).fetchone()
    if exists():
        return
    db.execute('BEGIN IMMEDIATE')
    try:
        if not exists():  # another process may have built it while this one waited
            db.execute(f"CREATE VIRTUAL TABLE {index} USING fts5(subject,{body},content='{table}',content_rowid='id',tokenize='porter unicode61')")
            db.execute(f"INSERT INTO {index}({index}) VALUES('rebuild')")
            db.execute(f'CREATE TRIGGER {index}_add AFTER INSERT ON {table} BEGIN INSERT INTO {index}(rowid,subject,{body}) VALUES(new.id,new.subject,new.{body}); END')
        db.execute('COMMIT')
    except BaseException as error:
        if db.in_transaction:
            db.execute('ROLLBACK')
        if isinstance(error, sqlite3.OperationalError) and 'fts5' in str(error):
            return  # SQLite built without FTS5: everything but search still works
        raise


def search(db, table, question, where, args, limit):
    """Rows of `table` (aliased t) matching any word, best first, with a positive `score`.

    `where` is trusted SQL; it is applied before the limit, so filtering never hides a match.
    A subject match counts twice as much as a body match.
    """
    # lower(), not casefold(): that would turn ß into ss, which the index does not do.
    terms = list(dict.fromkeys(WORD.findall(question.lower())))
    terms = ([term for term in terms if term not in COMMON] or terms)[:MAX_TERMS]
    if not terms:
        return []
    index = table + '_text'
    # Quoting makes every term a literal, so FTS5 operators in a question have no effect.
    match = ' OR '.join(f'"{term}"' for term in terms)
    return [dict(row) for row in db.execute(
        f'SELECT t.*,-bm25({index},2.0,1.0) AS score FROM {index} JOIN {table} t ON t.id={index}.rowid '
        f'WHERE {index} MATCH ? AND {where} ORDER BY score DESC,t.id DESC LIMIT ?', (match, *args, limit))]
