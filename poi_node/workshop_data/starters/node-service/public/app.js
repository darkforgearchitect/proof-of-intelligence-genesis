const [form, input, list, state] = ['form', '#text', '#notes', '#state'].map((name) => document.querySelector(name));

async function ask(path, options) {
  const reply = await fetch(path, options);
  const body = reply.status === 204 ? null : await reply.json();
  if (!reply.ok) throw new Error(body.error);
  return body;
}

async function show() {
  const { notes } = await ask('/api/notes');
  list.replaceChildren(...notes.map((note) => {
    const item = document.createElement('li');
    const text = document.createElement('span');
    text.textContent = note.text;
    const remove = document.createElement('button');
    remove.textContent = 'Delete';
    remove.setAttribute('aria-label', `Delete ${note.text}`);
    remove.addEventListener('click', () => change(() => ask(`/api/notes/${note.id}`, { method: 'DELETE' })));
    item.append(text, remove);
    return item;
  }));
  state.textContent = notes.length ? `${notes.length} saved` : 'Nothing saved yet';
}

async function change(work) {
  try {
    await work();
    await show();
  } catch (error) {
    state.textContent = `That did not work: ${error.message}`;
  }
}

form.addEventListener('submit', (event) => {
  event.preventDefault();
  change(async () => {
    await ask('/api/notes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: input.value }) });
    input.value = '';
    input.focus();
  });
});
change(async () => {});
