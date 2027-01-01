'use strict';
const NAMES = { todo: 'To do', doing: 'Doing', done: 'Done' };
const board = document.getElementById('board');
const status = document.getElementById('status');
const form = document.getElementById('add');
let tasks = [];

async function request(path, method = 'GET', body) {
  const response = await fetch(path, { method, ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) });
  const answer = await response.json().catch(() => ({ error: 'The answer could not be read.' }));
  if (!response.ok) throw Object.assign(new Error(answer.error), { status: response.status });
  return answer;
}

function button(text, label, action) {
  const made = document.createElement('button');
  made.type = 'button';
  made.textContent = text;
  made.setAttribute('aria-label', label);
  made.addEventListener('click', action);
  return made;
}

function card(task) {
  const item = document.createElement('li');
  item.dataset.id = task.id;
  const title = document.createElement('p');
  title.textContent = task.title;
  const actions = document.createElement('div');
  for (const [state, name] of Object.entries(NAMES)) {
    if (state !== task.state) actions.append(button(name, `Move "${task.title}" to ${name}`, () => change(task, { state })));
  }
  actions.append(button('Delete', `Delete "${task.title}"`, () => change(task, null)));
  item.append(title, actions);
  return item;
}

function draw() {
  for (const list of board.querySelectorAll('ul')) {
    const own = tasks.filter((task) => task.state === list.dataset.state);
    list.replaceChildren(...own.map(card));
    list.previousElementSibling.querySelector('span').textContent = own.length;
  }
  board.setAttribute('aria-busy', 'false');
}

async function load() {
  tasks = (await request('api/tasks')).tasks;
  draw();
}

/** Show the change at once, and take it back when the service refuses it. */
async function change(task, changes) {
  const before = tasks;
  tasks = changes ? tasks.map((other) => (other === task ? { ...task, ...changes } : other)) : tasks.filter((other) => other !== task);
  draw();
  const moved = board.querySelector(`li[data-id="${task.id}"] button`);
  (moved ?? form.elements.title).focus();
  try {
    const saved = await request(`api/tasks/${task.id}`, changes ? 'PATCH' : 'DELETE', { ...changes, version: task.version });
    if (changes) tasks = tasks.map((other) => (other.id === task.id ? saved : other));
    status.textContent = changes ? `Moved to ${NAMES[saved.state]}.` : 'Deleted.';
    const focused = document.activeElement?.closest('li')?.dataset.id;
    draw();
    if (focused) board.querySelector(`li[data-id="${focused}"] button`)?.focus();
  } catch (error) {
    tasks = before;
    draw();
    await recover(error);
  }
}

async function recover(error) {
  status.textContent = `Not saved: ${error.message}`;
  if (error.status === 409 || error.status === 404) await load().catch(() => {});
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const field = form.elements.title;
  const add = form.querySelector('button');
  add.disabled = true;
  try {
    tasks = [await request('api/tasks', 'POST', { title: field.value }), ...tasks];
    draw();
    field.value = '';
    status.textContent = 'Added.';
  } catch (error) {
    status.textContent = `Not saved: ${error.message}`;
  } finally {
    add.disabled = false;
    field.focus();
  }
});

load().then(
  () => { status.textContent = tasks.length ? '' : 'No tasks yet. Add the first one.'; },
  (error) => { board.setAttribute('aria-busy', 'false'); status.textContent = `The tasks could not be loaded: ${error.message}`; },
);
