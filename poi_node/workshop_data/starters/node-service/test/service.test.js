import assert from 'node:assert/strict';
import { mkdtemp, readdir, rm, writeFile } from 'node:fs/promises';
import { request } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { serve } from '../server.js';
import { Store } from '../store.js';

let folder, file, server, address;
const post = (value, headers = { 'Content-Type': 'application/json' }) => fetch(`${address}/api/notes`, { method: 'POST', headers, body: typeof value === 'string' ? value : JSON.stringify(value) });

before(async () => {
  folder = await mkdtemp(join(tmpdir(), 'notes-'));
  file = join(folder, 'notes-data.json');
  server = serve(await Store.open(file), () => {});
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  address = `http://127.0.0.1:${server.address().port}`;
});

after(async () => {
  server.closeAllConnections();
  await new Promise((done) => server.close(done));
  await rm(folder, { recursive: true, force: true });
});

test('adds, keeps and deletes a note', async () => {
  const made = await post({ text: '  <b>tea</b>  ' });
  assert.equal(made.status, 201);
  const note = await made.json();
  assert.equal(note.text, '<b>tea</b>');
  assert.deepEqual((await Store.open(file)).all(), [note]);
  assert.equal((await fetch(`${address}/api/notes/${note.id}`, { method: 'DELETE' })).status, 204);
  assert.equal((await fetch(`${address}/api/notes/${note.id}`, { method: 'DELETE' })).status, 404);
});

test('loses nothing when many write at once', async () => {
  await Promise.all(Array.from({ length: 20 }, (_, number) => post({ text: `note ${number}` })));
  assert.equal((await Store.open(file)).all().length, 20);
  assert.deepEqual(await readdir(folder), ['notes-data.json']);
});

test('refuses wrong input', async () => {
  for (const [value, status] of [[{ text: ' ' }, 400], [{ text: 5 }, 400], ['[1]', 400], ['{', 400], [{ text: 'x'.repeat(20_000) }, 413]]) assert.equal((await post(value)).status, status);
  assert.equal((await post('text=x', { 'Content-Type': 'application/x-www-form-urlencoded' })).status, 415);
  assert.equal((await fetch(`${address}/../store.js`)).status, 404);
});

test('refuses another host name, which a hostile page could use', async () => {
  const status = await new Promise((done, failed) => request(`${address}/api/notes`, { headers: { Host: 'evil.example' } }, (reply) => done(reply.resume().statusCode)).on('error', failed).end());
  assert.equal(status, 403);
});

test('does not replace a damaged file', async () => {
  const broken = join(folder, 'broken.json');
  await writeFile(broken, '[{');
  await assert.rejects(Store.open(broken));
  await rm(broken);
});
