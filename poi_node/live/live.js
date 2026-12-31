const $ = id => document.getElementById(id);
const token = new URLSearchParams(location.hash.slice(1)).get('token') ?? sessionStorage.getItem('token') ?? '';
if (token) sessionStorage.setItem('token', token);
history.replaceState(null, '', location.pathname);

const BLOCK = 0.04, PRE_ROLL = 8, PAUSE = 20, LONGEST = 25 / BLOCK, SHORTEST = 6; // in blocks of 40 ms
let info = {};

function problem(text = '') { $('problem').textContent = text; }

async function api(path, body, headers = {}) {
  let response;
  try {
    response = await fetch('/api/v1/' + path, {method: body === undefined ? 'GET' : 'POST', body, headers: {Authorization: 'Bearer ' + token, ...headers}});
  } catch {
    throw new Error('PoI Live is not running. Start it again and open the new link.');
  }
  const data = await response.json();
  if (response.status === 401) throw new Error('This link has expired. Open the newest link from the PoI Live window.');
  if (!response.ok) throw new Error(data.error);
  if (body !== undefined) $('computer').textContent = data.warning ?? '';
  return data;
}

// Activity log. Text from models and memory is only ever set as textContent.
function element(name, text, parent) {
  const node = document.createElement(name);
  if (text) node.textContent = text;
  parent?.append(node);
  return node;
}

// Plain text, with fenced code shown as code.
function write(text, parent) {
  text.split(/^[ \t]*```[^\n]*\n?/m).forEach((part, i) => {
    if (part.trim()) element(i % 2 ? 'pre' : 'span', part.replace(/^\n+|\s+$/g, ''), parent).classList.toggle('code', i % 2 === 1);
  });
}

function log(kind, text, {items = [], save, failed} = {}) {
  const entry = element('li');
  entry.classList.toggle('failed', !!failed);
  element('small', `${new Date().toLocaleTimeString()} · ${kind}`, entry);
  write(text, entry);
  if (save && !info.read_only) {
    const button = element('button', 'Save as note', entry);
    button.onclick = async () => {
      button.disabled = true;
      try {
        await api('note', JSON.stringify({kind: save, text}));
        button.textContent = 'Saved, unverified';
      } catch (error) {
        button.disabled = false;
        problem(error.message);
      }
    };
  }
  if (items.length) {
    const list = element('ul', '', entry);
    for (const item of items) {
      const row = element('li', item.text ?? item.detail ?? '', list);
      const about = [item.subject, item.from && 'from ' + item.from, item.trust, item.level, item.ref].filter(Boolean).join(' · ');
      if (about) element('small', about, row);
    }
  }
  $('log').prepend(entry);
  while ($('log').children.length > 200) $('log').lastChild.remove();
  $('empty').hidden = true;
}

// The conversation lives only in this page. A new persona starts a new one.
let talkedAbout = [];
function choosePersona(name) {
  if ($('persona').value !== name || talkedAbout.length) talkedAbout = [];
  $('persona').value = name;
}
function listPersonas(personas) {
  $('persona').replaceChildren(...personas.map(persona => new Option(persona.title, persona.name)));
}
function listLounge({agents, swarms, recent}) {
  const ticked = new Set(others());
  const names = [...Object.entries(agents), ...Object.entries(swarms).map(([name, members]) => [name, `Swarm ${name.slice(1)} (${members.join(', ')})`])];
  $('others').querySelectorAll('label').forEach(label => label.remove());
  for (const [name, title] of names) {
    const label = element('label', '', $('others')), box = element('input', '', label);
    label.className = 'check';
    Object.assign(box, {type: 'checkbox', value: name, checked: ticked.has(name)});
    label.append(title);
  }
  showOthers();
  $('feed').replaceChildren(...recent.toReversed().map(item => {
    const entry = element('li');
    element('small', `${new Date(item.at).toLocaleString()} · ` + (item.lesson ? `Lesson from ${item.from} · ${item.trust}` : `${item.from} to ${item.to.join(', ')}`), entry);
    if (item.title) element('strong', item.title, entry);
    write(item.text, entry);
    return entry;
  }));
  $('quiet').hidden = recent.length > 0;
}
const others = () => [...$('others').querySelectorAll('input:checked')].map(box => box.value);
function showOthers() { $('asked').textContent = others().length ? `(${others().length} chosen)` : ''; }
const refresh = async () => listLounge(await api('lounge'));

// The server answers one speaker per request, so each answer appears as soon as it is ready.
let thread;
async function ask(text, to) {
  $('busy').hidden = false;
  try {
    const {message_id, speakers, outside} = await api('ask', JSON.stringify({text, to, thread}));
    thread ??= message_id;
    log(`You to ${to.join(', ')}`, text);
    if (outside.length) log('Lounge', `Left for ${outside.join(', ')}. They answer when they next read their messages.`);
    for (const speaker of speakers) {
      $('busy').textContent = `${speaker} is thinking…`;
      const answer = await api('answer', JSON.stringify({message_id, speaker}));
      log([answer.from, answer.checked, answer.used?.length && 'used ' + answer.used.join(', ')].filter(Boolean).join(' · '), answer.text);
      say(answer.text.replace(/^[ \t]*```[\s\S]*?^[ \t]*```/gm, ' (code) '));
    }
  } finally {
    $('busy').hidden = true;
    $('busy').textContent = 'Thinking…';
    refresh().catch(error => problem(error.message));
  }
}

async function run(text, spoken) {
  if (others().length) return ask(text, [...new Set([$('persona').value, ...others()])]);
  $('busy').hidden = false;
  try {
    const persona = $('persona').value;
    const command = await api('command', JSON.stringify({text, spoken, persona, history: talkedAbout.slice(-20)}));
    if (command.persona && persona === $('persona').value) talkedAbout.push({role: 'user', content: text}, {role: 'assistant', content: command.say});
    await showCommand(command);
  } finally { $('busy').hidden = true; }
}

let speaking = false;
function say(text) {
  if (!$('speak').checked || !window.speechSynthesis) return;
  // Only voices installed on this computer: others send the text to an online service.
  const voices = speechSynthesis.getVoices().filter(voice => voice.localService);
  const voice = voices.find(voice => voice.lang.startsWith(navigator.language.slice(0, 2))) ?? voices[0];
  if (!voice) return;
  speechSynthesis.cancel();
  const speech = new SpeechSynthesisUtterance(text);
  speech.voice = voice;
  speech.onstart = () => { speaking = true; };
  speech.onend = speech.onerror = () => { speaking = false; };
  speechSynthesis.speak(speech);
}

function showCommand(command) {
  const shown = ['search', 'messages', 'report'].includes(command.action) ? command.items : [];
  const tools = command.used?.map(call => call.tool + (call.ok ? '' : ' failed')) ?? [];
  if (command.action === 'ask') return ask(command.items[0].text, [command.items[0].to]);
  const details = [command.persona, command.checked, tools.length && 'used ' + tools.join(', '), command.memory?.length && 'read ' + command.memory.join(', ')].filter(Boolean);
  log([`You: ${command.heard}`, ...details].join(' · '), shown.length ? `${shown.length} found` : command.say, {items: shown, failed: command.action === 'refused'});
  if (command.action === 'persona') choosePersona(command.items[0].name);
  if (command.action === 'look') return camera ? describe() : problem('Start the camera first.');
  if (command.action === 'stop') setListening(false);
  say(command.say.replace(/^[ \t]*```[\s\S]*?^[ \t]*```/gm, ' (code) '));
  if (['tell', 'lesson'].includes(command.action)) refresh().catch(error => problem(error.message));
}

// Microphone. The device is opened on the first use and released as soon as it is not needed.
let mic = null, opening = null, listening = false, talking = false;
let clip = [], recent = [], quiet = 0, voiced = 0, floor = 0.005;

async function openMic() {
  if (mic) return;
  opening ??= (async () => {
    const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true}});
    const context = new AudioContext();
    await context.audioWorklet.addModule('/capture.js');
    const node = new AudioWorkletNode(context, 'capture', {numberOfOutputs: 0, channelCount: 1, channelCountMode: 'explicit'});
    context.createMediaStreamSource(stream).connect(node);
    node.port.onmessage = event => heard(event.data);
    stream.getAudioTracks()[0].onended = () => { stopMic(); problem('The microphone was disconnected.'); };
    await context.resume();
    mic = {stream, context};
  })().finally(() => { opening = null; });
  await opening;
}

function stopMic() {
  if (mic) {
    mic.stream.getTracks().forEach(track => { track.onended = null; track.stop(); });
    mic.context.close();
  }
  mic = null; listening = talking = false; clip = []; recent = []; voiced = quiet = 0;
  $('level').value = 0;
  showMic();
}

function showMic() {
  $('mic-state').textContent = talking ? 'Listening to a command' : listening ? 'Listening' : 'Off';
  $('mic-state').classList.toggle('on', talking || listening);
  $('talk').classList.toggle('on', talking);
  $('listen').setAttribute('aria-pressed', listening);
  $('listen').textContent = listening ? 'Stop listening' : 'Keep listening';
}

function heard(block) {
  let sum = 0;
  for (const value of block) sum += value * value;
  const level = Math.sqrt(sum / block.length);
  $('level').value = Math.min(1, Math.sqrt(level) * 1.6);
  if (talking) { if (clip.length < LONGEST) clip.push(block); return; }
  if (!listening || speaking) { clip = []; recent = []; voiced = 0; return; } // do not hear our own answers
  // The background level follows quiet sound quickly and loud sound slowly.
  floor += (level - floor) * (level < floor ? 0.2 : 0.002);
  const loud = level > Math.max(0.006, floor * 3);
  if (!clip.length) {
    recent.push(block);
    if (recent.length > PRE_ROLL) recent.shift();
    if (loud) { clip = recent; recent = []; quiet = 0; voiced = 1; }
    return;
  }
  clip.push(block);
  if (loud) voiced++;
  quiet = loud ? 0 : quiet + 1;
  if (quiet >= PAUSE || clip.length >= LONGEST) {
    if (voiced >= SHORTEST) send(clip, 'listen');
    clip = []; voiced = 0;
  }
}

function wav(blocks, rate) {
  const count = blocks.reduce((total, block) => total + block.length, 0);
  const view = new DataView(new ArrayBuffer(44 + count * 2));
  const text = (at, value) => [...value].forEach((letter, i) => view.setUint8(at + i, letter.charCodeAt(0)));
  text(0, 'RIFF'); view.setUint32(4, 36 + count * 2, true); text(8, 'WAVEfmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, count * 2, true);
  let at = 44;
  for (const block of blocks) for (const value of block) { view.setInt16(at, Math.max(-1, Math.min(1, value)) * 32767, true); at += 2; }
  return view.buffer;
}

// One clip at a time and in order, so a slow model cannot build up parallel work.
let queue = Promise.resolve(), waiting = 0;
function send(blocks, mode) {
  if (waiting >= 5) return problem('The speech model cannot keep up, so some speech was skipped.');
  waiting++;
  const body = wav(blocks, mic.context.sampleRate);
  $('mic-help').textContent = 'Transcribing…';
  queue = queue.then(async () => {
    try {
      const {text, spoken} = await api('audio', body, {'Content-Type': 'audio/wav', 'X-Mode': mode});
      problem();
      if (spoken != null) await run(spoken, true);
      else if (text) log('Heard', text, {save: 'speech'});
      else if (mode === 'command') log('You', 'I did not hear any words.', {failed: true});
    } catch (error) { problem(error.message); }
    if (!--waiting) showHelp();
  });
}

const micProblem = error => problem(error.name === 'NotAllowedError' ? 'The browser blocked the microphone. Allow it in the address bar, then try again.'
  : error.name === 'NotFoundError' ? 'No microphone was found.' : `The microphone could not start: ${error.message}`);

let held = false;
async function talk() {
  if (held || $('talk').disabled) return;
  held = true;
  try { await openMic(); } catch (error) { held = false; return micProblem(error); }
  if (!held) { if (!listening) stopMic(); return; } // released while the browser was asking
  window.speechSynthesis?.cancel();
  speaking = false; clip = []; talking = true;
  showMic();
}
function release() {
  if (!held) return;
  held = false;
  if (!talking) return;
  talking = false;
  const blocks = clip;
  clip = [];
  if (blocks.length >= SHORTEST) send(blocks, 'command');
  else problem('Hold the button while you speak.');
  if (listening) showMic(); else stopMic();
}
async function setListening(on) {
  if (!on) return stopMic();
  try { await openMic(); } catch (error) { return micProblem(error); }
  listening = true;
  problem();
  showMic();
}

$('talk').onpointerdown = event => { $('talk').setPointerCapture(event.pointerId); talk(); };
$('talk').onpointerup = $('talk').onpointercancel = release;
$('talk').oncontextmenu = event => event.preventDefault();
$('listen').onclick = () => setListening(!listening);
const typing = event => event.target.closest('input:not([type=checkbox]), select, textarea');
addEventListener('keydown', event => { if (event.code === 'Space' && !typing(event)) { if (event.target.closest('button:not(#talk), [type=checkbox]')) return; event.preventDefault(); if (!event.repeat) talk(); } });
addEventListener('keyup', event => { if (event.code === 'Space' && held) { event.preventDefault(); release(); } });
addEventListener('blur', release);

// Camera
let camera = null, timer = 0, last = null, looking = false;
const small = Object.assign(document.createElement('canvas'), {width: 32, height: 18}).getContext('2d', {willReadFrequently: true});

function grey() {
  small.drawImage($('video'), 0, 0, 32, 18);
  const {data} = small.getImageData(0, 0, 32, 18);
  return Array.from({length: 576}, (_, i) => (data[i * 4] + data[i * 4 + 1] + data[i * 4 + 2]) / 3);
}

async function describe(onlyIfChanged = false) {
  if (!camera || looking || !$('video').videoWidth) return;
  const view = grey();
  if (onlyIfChanged && last && view.reduce((sum, value, i) => sum + Math.abs(value - last[i]), 0) / view.length < 8) return;
  looking = true;
  last = view;
  $('cam-state').textContent = 'On, describing…';
  try {
    const {videoWidth: width, videoHeight: height} = $('video'), scale = Math.min(1, 768 / Math.max(width, height));
    const canvas = Object.assign(document.createElement('canvas'), {width: Math.round(width * scale), height: Math.round(height * scale)});
    canvas.getContext('2d').drawImage($('video'), 0, 0, canvas.width, canvas.height);
    const picture = await new Promise(done => canvas.toBlob(done, 'image/jpeg', 0.85));
    const {text} = await api('image', picture, {'Content-Type': 'image/jpeg'});
    problem();
    log('Camera', text, {save: 'camera'});
    if (!onlyIfChanged) say(text);
  } catch (error) {
    last = null;
    problem(error.message);
  }
  looking = false;
  if (camera) $('cam-state').textContent = 'On';
}

function stopCamera() {
  camera?.getTracks().forEach(track => { track.onended = null; track.stop(); });
  camera = last = null;
  clearInterval(timer);
  $('watch').value = '0';
  $('video').srcObject = null;
  showCamera();
}
function showCamera() {
  $('video').hidden = !camera;
  $('look').disabled = $('watch').disabled = !camera;
  $('camera').setAttribute('aria-pressed', !!camera);
  $('camera').textContent = camera ? 'Stop camera' : 'Start camera';
  $('cam-state').textContent = camera ? 'On' : 'Off';
  $('cam-state').classList.toggle('on', !!camera);
}
$('camera').onclick = async () => {
  if (camera) return stopCamera();
  try {
    camera = await navigator.mediaDevices.getUserMedia({video: {width: {ideal: 1280}, height: {ideal: 720}}});
    camera.getVideoTracks()[0].onended = () => { stopCamera(); problem('The camera was disconnected.'); };
    $('video').srcObject = camera;
    showCamera();
    await $('video').play();
    problem();
  } catch (error) {
    stopCamera();
    problem(error.name === 'NotAllowedError' ? 'The browser blocked the camera. Allow it in the address bar, then try again.'
      : error.name === 'NotFoundError' ? 'No camera was found.' : `The camera could not start: ${error.message}`);
  }
};
$('look').onclick = () => describe();
$('watch').onchange = () => {
  clearInterval(timer);
  const seconds = Number($('watch').value);
  if (seconds) { describe(true); timer = setInterval(() => describe(true), seconds * 1000); }
};

$('typed').onsubmit = async event => {
  event.preventDefault();
  const text = $('text').value.trim();
  if (!text) return;
  try {
    $('text').value = '';
    problem();
    await run(text, false);
  } catch (error) { $('text').value ||= text; problem(error.message); }
};
$('persona').onchange = () => { talkedAbout = []; };
$('edit').onclick = () => {
  const open = $('new-persona').hidden;
  $('new-persona').hidden = !open;
  $('edit').setAttribute('aria-expanded', open);
  if (open) $('title').focus();
};
$('new-persona').onsubmit = async event => {
  event.preventDefault();
  try {
    const {name, personas} = await api('persona', JSON.stringify({title: $('title').value, instructions: $('role').value}));
    listPersonas(personas);
    choosePersona(name);
    $('new-persona').reset();
    $('edit').click();
    problem();
  } catch (error) { problem(error.message); }
};
$('others').onchange = () => { thread = undefined; showOthers(); };
$('refresh').onclick = () => refresh().then(() => problem(), error => problem(error.message));
$('new-swarm').onsubmit = async event => {
  event.preventDefault();
  try {
    const members = others().filter(name => !name.startsWith('#'));
    if (!members.length) throw new Error('Tick at least one agent first.');
    await api('swarm', JSON.stringify({name: $('swarm').value, members}));
    $('new-swarm').reset();
    await refresh();
    problem();
  } catch (error) { problem(error.message); }
};
$('new-lesson').onsubmit = async event => {
  event.preventDefault();
  try {
    await api('lesson', JSON.stringify({title: $('lesson-title').value, lesson: $('lesson').value, language: $('lesson-language').value}));
    $('new-lesson').reset();
    await refresh();
    problem();
  } catch (error) { problem(error.message); }
};
$('clear').onclick = () => { talkedAbout = []; thread = undefined; $('log').replaceChildren(); $('empty').hidden = false; };
addEventListener('pagehide', () => { stopMic(); stopCamera(); });

function showHelp() {
  $('mic-help').textContent = info.speech ? `While PoI keeps listening, start a command with “${info.wake_word[0].toUpperCase() + info.wake_word.slice(1)}”. Other speech is only transcribed.`
    : 'Start PoI Live with --speech-model to use the microphone.';
}
try {
  info = await api('info');
  $('space').textContent = `Memory: ${info.namespace}${info.read_only ? ' (read-only)' : ''}`;
  $('help').textContent = info.help;
  listPersonas(info.personas);
  $('persona').disabled = !info.chat;
  $('edit').hidden = $('new-swarm').hidden = info.read_only || !info.chat;
  $('also').hidden = info.read_only || !info.chat;
  $('new-lesson').hidden = info.read_only;
  for (const language of info.languages) $('lesson-language').append(new Option(language, language));
  await refresh();
  // Outside agents write at any time; look only while the page is seen.
  setInterval(() => { if (!document.hidden && $('busy').hidden && !$('also').contains(document.activeElement)) refresh().catch(error => problem(error.message)); }, 15000);
  $('talk').disabled = $('listen').disabled = !info.speech;
  $('camera').disabled = !info.vision;
  showHelp();
} catch (error) { problem(error.message); }
