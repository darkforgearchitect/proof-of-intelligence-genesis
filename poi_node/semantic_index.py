"""Search by meaning with a local Ollama embedding model. Optional; nothing leaves this computer.

Vectors are cached by the hash of the text they came from, so they can never go stale and the
cache can be deleted at any time.
"""
from __future__ import annotations
import hashlib
import json
import math
import operator
import sqlite3
import urllib.error
import urllib.request
from array import array
from urllib.parse import urlsplit

# Query and document prefixes these models were trained with; others get the plain text.
PREFIXES = {'nomic-embed-text': ('search_query: ', 'search_document: '),
            'mxbai-embed-large': ('Represent this sentence for searching relevant passages: ', '')}
BATCH = 32
_dot = getattr(math, 'sumprod', None) or (lambda a, b: sum(map(operator.mul, a, b)))  # sumprod needs Python 3.12


class EmbeddingError(RuntimeError):
    """The embedding model could not be used; word search still works."""


class OllamaEmbedder:
    def __init__(self, model, url='http://127.0.0.1:11434', timeout=60):
        parts = urlsplit(url)
        if parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('the embedding server must be on this computer')
        self.model, self.url, self.timeout = model, url.rstrip('/'), timeout
        self._query, self._document = PREFIXES.get(model.partition(':')[0], ('', ''))
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # ignore proxy settings

    def query(self, text):
        return self._embed([self._query + text])[0]

    def documents(self, texts):
        return self._embed([self._document + text for text in texts])

    def _embed(self, texts):
        body = json.dumps({'model': self.model, 'input': texts, 'truncate': True}).encode('utf-8')
        request = urllib.request.Request(self.url + '/api/embed', body, {'Content-Type': 'application/json'})
        try:
            with self._open(request, timeout=self.timeout) as response:
                vectors = [_unit(vector) for vector in json.load(response)['embeddings']]
        except urllib.error.HTTPError as error:
            raise EmbeddingError(f'Ollama refused {self.model}: {error.read(500).decode("utf-8", "replace")}') from error
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise EmbeddingError(f'Ollama is not answering at {self.url}: {error}') from error
        if len(vectors) != len(texts):
            raise EmbeddingError('Ollama returned the wrong number of embeddings')
        return vectors


def _unit(vector):
    length = math.sqrt(_dot(vector, vector))
    if not length or not math.isfinite(length):
        raise ValueError('unusable embedding')
    return array('f', [value / length for value in vector])


class SemanticIndex:
    def __init__(self, path, embedder):
        self.embedder = embedder
        self.db = sqlite3.connect(str(path), isolation_level=None, timeout=15)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS vectors(model TEXT NOT NULL, digest BLOB NOT NULL, vector BLOB NOT NULL, PRIMARY KEY(model,digest))')

    def close(self):
        self.db.close()

    def rank(self, question, texts, build=256):
        """Return ([(position, similarity)] best first, number of texts not yet indexed).

        At most `build` missing vectors are made per call, taken in the order given, so the first
        search over a large memory stays responsive. Pass None to index everything.
        """
        digests = [hashlib.sha256(text.encode('utf-8')).digest() for text in texts]
        vectors = self._load(set(digests))
        missing = {digest: text for digest, text in zip(digests, texts) if digest not in vectors}
        todo = list(missing.items())[:build]
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start + BATCH]
            made = self.embedder.documents([text for _, text in batch])
            self.db.execute('BEGIN IMMEDIATE')
            self.db.executemany('INSERT OR IGNORE INTO vectors VALUES(?,?,?)', [(self.embedder.model, digest, vector.tobytes()) for (digest, _), vector in zip(batch, made)])
            self.db.execute('COMMIT')
            vectors.update((digest, vector) for (digest, _), vector in zip(batch, made))
        if question is None or not vectors:
            return [], len(missing) - len(todo)
        query = self.embedder.query(question)
        scored = [(position, _dot(query, vectors[digest])) for position, digest in enumerate(digests)
                  if digest in vectors and len(vectors[digest]) == len(query)]
        return sorted(scored, key=lambda item: -item[1]), len(missing) - len(todo)

    def _load(self, digests):
        found = {}
        for digest, blob in self.db.execute('SELECT digest,vector FROM vectors WHERE model=?', (self.embedder.model,)):
            if digest in digests:
                found[digest] = array('f')
                found[digest].frombytes(blob)
        return found
