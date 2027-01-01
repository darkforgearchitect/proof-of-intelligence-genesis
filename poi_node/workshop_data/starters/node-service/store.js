// Keeps notes in one JSON file. Each change is written to a new file first, so a crash leaves the old one whole.
import { randomUUID } from 'node:crypto';
import { readFile, rename, rm, writeFile } from 'node:fs/promises';

const MOST = 1000;

export class Refused extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export class Store {
  #file;
  #notes;
  #last = Promise.resolve();

  constructor(file, notes) {
    this.#file = file;
    this.#notes = notes;
  }

  static async open(file) {
    try {
      return new Store(file, JSON.parse(await readFile(file, 'utf8')));
    } catch (error) {
      if (error.code === 'ENOENT') return new Store(file, []);
      throw error; // a damaged file must not be replaced by an empty one
    }
  }

  all() {
    return this.#notes;
  }

  add(text) {
    if (typeof text !== 'string' || !text.trim() || text.length > 500) throw new Refused(400, 'text must be 1 to 500 characters');
    return this.#change((notes) => {
      if (notes.length >= MOST) throw new Refused(409, `there are already ${MOST} notes`);
      const note = { id: randomUUID(), text: text.trim(), at: new Date().toISOString() };
      return [[note, ...notes], note];
    });
  }

  remove(id) {
    return this.#change((notes) => {
      const left = notes.filter((note) => note.id !== id);
      if (left.length === notes.length) throw new Refused(404, 'there is no such note');
      return [left, null];
    });
  }

  // One change after the other: two at once would each write a file without the other's note.
  #change(work) {
    const done = this.#last.then(async () => {
      const [notes, result] = work(this.#notes);
      const next = `${this.#file}.${randomUUID()}.tmp`;
      try {
        await writeFile(next, JSON.stringify(notes), { encoding: 'utf8', flag: 'wx' });
        await rename(next, this.#file);
      } finally {
        await rm(next, { force: true });
      }
      this.#notes = notes;
      return result;
    });
    this.#last = done.catch(() => {});
    return done;
  }
}
