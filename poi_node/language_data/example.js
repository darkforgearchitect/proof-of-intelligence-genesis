'use strict';
const { readFile } = require('node:fs/promises');

/** Count how often each word occurs, most frequent first. */
function countWords(text) {
  const counts = new Map();
  for (const word of text.toLowerCase().match(/\p{L}+/gu) ?? []) {
    counts.set(word, (counts.get(word) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

async function main() {
  const [path] = process.argv.slice(2);
  if (!path) throw new Error('usage: node words.js FILE');
  for (const [word, count] of countWords(await readFile(path, 'utf8'))) console.log(`${count} ${word}`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
