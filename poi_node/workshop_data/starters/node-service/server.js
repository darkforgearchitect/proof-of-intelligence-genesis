// Serves notes on this computer: GET and POST /api/notes, DELETE /api/notes/ID, and the page.
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Refused, Store } from './store.js';

const here = dirname(fileURLToPath(import.meta.url));
const PAGES = { '/': ['index.html', 'text/html'], '/app.js': ['app.js', 'text/javascript'] };
const BODY = 10_000; // bytes
const HEADERS = {
  'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'Cache-Control': 'no-store',
};

async function read(request) {
  // A page of another site can send a form without asking, but not JSON.
  if (!/^application\/json\b/.test(request.headers['content-type'] ?? '')) throw new Refused(415, 'send application/json');
  const parts = [];
  let size = 0;
  for await (const part of request) {
    size += part.length;
    if (size > BODY) throw new Refused(413, `send at most ${BODY} bytes`);
    parts.push(part);
  }
  try {
    const value = JSON.parse(Buffer.concat(parts).toString('utf8'));
    if (value === null || typeof value !== 'object' || Array.isArray(value)) throw new SyntaxError();
    return value;
  } catch {
    throw new Refused(400, 'the body must be a JSON object');
  }
}

async function answer(request, store) {
  const host = request.headers.host ?? '';
  const port = request.socket.localPort;
  if (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`) throw new Refused(403, 'unknown host');
  const path = new URL(request.url, 'http://localhost').pathname;
  if (request.method === 'GET' && Object.hasOwn(PAGES, path)) {
    const [file, kind] = PAGES[path];
    return [200, `${kind}; charset=utf-8`, await readFile(join(here, 'public', file))];
  }
  const json = (status, value) => [status, 'application/json', JSON.stringify(value)];
  if (path === '/api/notes' && request.method === 'GET') return json(200, { notes: store.all() });
  if (path === '/api/notes' && request.method === 'POST') return json(201, await store.add((await read(request)).text));
  const id = /^\/api\/notes\/([0-9a-f-]{36})$/.exec(path)?.[1];
  if (id && request.method === 'DELETE') {
    await store.remove(id);
    return [204, 'application/json', ''];
  }
  throw new Refused(404, 'there is nothing here');
}

export function serve(store, log = console.log) {
  const server = createServer(async (request, response) => {
    const began = performance.now();
    let result;
    try {
      result = await answer(request, store);
    } catch (error) {
      if (!(error instanceof Refused)) log(JSON.stringify({ error: String(error?.stack ?? error) }));
      const [status, message] = error instanceof Refused ? [error.status, error.message] : [500, 'something went wrong here'];
      result = [status, 'application/json', JSON.stringify({ error: message })];
    }
    const [status, kind, body] = result;
    // After an error part of the request may be unread, so the connection ends.
    response.writeHead(status, { ...HEADERS, 'Content-Type': kind, ...(status >= 400 ? { Connection: 'close' } : {}) });
    response.end(body);
    log(JSON.stringify({ method: request.method, status, ms: Math.round(performance.now() - began) }));
  });
  server.requestTimeout = 20_000;
  return server;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.PORT ?? 8000);
  const server = serve(await Store.open(process.env.NOTES_FILE ?? 'notes-data.json'));
  server.listen(port, '127.0.0.1', () => console.log(`http://127.0.0.1:${server.address().port}`));
  for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => server.close(() => process.exit(0)));
}
