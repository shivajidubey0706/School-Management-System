// Public chat assistant. All text is inserted as text, never as HTML.
const panel = document.getElementById('chat');
const opener = document.getElementById('chat-open');
const logBox = document.getElementById('chat-log');
const chatForm = panel.querySelector('form');
const entry = chatForm.querySelector('input[type=text]');
const token = chatForm.querySelector('[name=csrfmiddlewaretoken]').value;
const starters = ['How can I apply for admission?', 'What classes are available?', 'What documents are required?', 'How can I apply for a teaching job?'];
let loaded = false;

function bubble(text, kind) {
  const node = document.createElement('div');
  node.className = 'bubble ' + kind;
  // Turn this website's own paths into links.
  let last = 0;
  for (const match of kind === 'visitor' ? [] : text.matchAll(/(?<![\w/:.])\/(?:[a-z0-9-]+\/)+/g)) {
    node.append(text.slice(last, match.index));
    const link = document.createElement('a');
    link.href = match[0];
    link.textContent = match[0];
    node.append(link);
    last = match.index + match[0].length;
  }
  node.append(text.slice(last));
  logBox.append(node);
  logBox.scrollTop = logBox.scrollHeight;
  return node;
}

function welcome() {
  logBox.replaceChildren();
  bubble('Hello! I can answer questions about admissions, classes, facilities and teaching jobs. What would you like to know?', 'saved');
  const chips = document.createElement('div');
  chips.className = 'chips';
  for (const text of starters) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = text;
    button.addEventListener('click', () => send(text));
    chips.append(button);
  }
  logBox.append(chips);
}

async function call(url, body) {
  const response = await fetch(url, body ? {method: 'POST', body, headers: {'X-CSRFToken': token}} : {});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || 'The assistant is not available right now. Please contact the school office.');
  return data;
}

async function send(question) {
  if (chatForm.dataset.busy || !question.trim()) return;
  chatForm.dataset.busy = '1';
  logBox.querySelector('.chips')?.remove();
  bubble(question, 'visitor');
  entry.value = '';
  const wait = document.createElement('div');
  wait.className = 'bubble typing';
  wait.setAttribute('aria-label', 'The assistant is typing');
  wait.append(...[1, 2, 3].map(() => document.createElement('i')));
  logBox.append(wait);
  logBox.scrollTop = logBox.scrollHeight;
  const body = new FormData();
  body.set('question', question);
  try {
    const data = await call(panel.dataset.ask, body);
    wait.remove();
    bubble(data.text, data.source);
  } catch (error) {
    wait.remove();
    bubble(error instanceof TypeError ? 'You seem to be offline. Please try again.' : error.message, 'error');
  }
  delete chatForm.dataset.busy;
  entry.focus();
}

opener.hidden = false;
opener.addEventListener('click', async () => {
  panel.hidden = false;
  opener.hidden = true;
  opener.setAttribute('aria-expanded', 'true');
  entry.focus();
  if (loaded) return;
  loaded = true;
  welcome();
  const data = await call(panel.dataset.history).catch(() => ({messages: []}));
  if (data.messages.length && !logBox.querySelector('.visitor')) {
    logBox.querySelector('.chips')?.remove();
    for (const message of data.messages) bubble(message.text, message.source);
  }
});
function close() {
  panel.hidden = true;
  opener.hidden = false;
  opener.setAttribute('aria-expanded', 'false');
  opener.focus();
}
panel.querySelector('[data-close]').addEventListener('click', close);
panel.addEventListener('keydown', event => { if (event.key === 'Escape') close(); });
panel.querySelector('[data-clear]').addEventListener('click', async () => {
  await call(panel.dataset.clear, new FormData()).catch(() => {});
  welcome();
});
chatForm.addEventListener('submit', event => { event.preventDefault(); send(entry.value); });
