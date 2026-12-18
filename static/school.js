// Behaviour shared by the public website, the portal and the office.
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const make = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

// Navigation panels (public menu and office sidebar)
for (const button of document.querySelectorAll('[data-toggle]')) {
  button.addEventListener('click', () => {
    const open = button.getAttribute('aria-expanded') !== 'true';
    button.setAttribute('aria-expanded', String(open));
    document.getElementById(button.dataset.toggle).classList.toggle('open', open);
  });
}
const closeDrops = except => {
  for (const drop of document.querySelectorAll('.drop.open')) {
    if (drop !== except) {
      drop.classList.remove('open');
      drop.querySelector('button').setAttribute('aria-expanded', 'false');
    }
  }
};
for (const drop of document.querySelectorAll('.drop')) {
  const button = drop.querySelector('button');
  button.addEventListener('click', () => {
    closeDrops(drop);
    button.setAttribute('aria-expanded', String(drop.classList.toggle('open')));
  });
}
document.addEventListener('click', event => { if (!event.target.closest('.drop')) closeDrops(); });
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  const open = document.querySelector('.drop.open button');
  closeDrops();
  if (open) open.focus();
});

// The homepage header turns solid once the visitor scrolls
const masthead = document.querySelector('.home .masthead');
if (masthead) {
  const settle = () => masthead.classList.toggle('clear', scrollY < 60);
  addEventListener('scroll', settle, {passive: true});
  settle();
}

// Bring the open tab into view when the row of tabs is wider than the screen
const tab = document.querySelector('.tabs [aria-current]');
if (tab) tab.parentElement.scrollLeft = tab.offsetLeft - 60;

// Hero slider
const hero = document.querySelector('[data-slider]');
if (hero) {
  const slides = [...hero.querySelectorAll('.slide')];
  const pause = hero.querySelector('[data-pause]');
  const place = hero.querySelector('[data-count-slides]');
  let index = 0, timer = null;
  const show = next => {
    index = (next + slides.length) % slides.length;
    slides.forEach((slide, i) => { slide.classList.toggle('on', i === index); slide.inert = i !== index; });
    place.textContent = `${index + 1} / ${slides.length}`;
  };
  const stop = () => { clearInterval(timer); timer = null; pause.textContent = 'Play'; };
  const play = () => { timer = setInterval(() => show(index + 1), 7000); pause.textContent = 'Pause'; };
  hero.querySelector('[data-prev]').addEventListener('click', () => { show(index - 1); stop(); });
  hero.querySelector('[data-next]').addEventListener('click', () => { show(index + 1); stop(); });
  pause.addEventListener('click', () => (timer ? stop() : play()));
  show(0);
  if (slides.length > 1) {
    hero.querySelector('.hero-controls').hidden = false;
    if (calm) stop(); else play();
  }
}

// Reveal sections below the first screen, and count statistics up once
const seen = new IntersectionObserver(entries => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    seen.unobserve(entry.target);
    entry.target.classList.add('seen');
    if (entry.target.dataset.count && !calm) count(entry.target);
  }
}, {threshold: 0.12});
function count(node) {
  const goal = Number(node.dataset.count), start = performance.now();
  const step = now => {
    const part = Math.min((now - start) / 1300, 1);
    node.textContent = Math.round(goal * (1 - (1 - part) ** 3)).toLocaleString('en-IN');
    if (part < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
for (const node of document.querySelectorAll('.reveal')) {
  if (node.getBoundingClientRect().top < innerHeight) node.classList.add('seen');
  else seen.observe(node);
}
document.documentElement.classList.add('js');
document.querySelectorAll('[data-count]').forEach(node => seen.observe(node));

// Placeholder shimmer while photographs load
for (const image of document.querySelectorAll('.media img')) {
  if (image.complete) continue;
  const box = image.closest('.media');
  box.classList.add('wait');
  for (const name of ['load', 'error']) image.addEventListener(name, () => box.classList.remove('wait'), {once: true});
}

// Photo viewer
for (const link of document.querySelectorAll('[data-lightbox]')) {
  link.addEventListener('click', event => {
    event.preventDefault();
    const source = link.querySelector('img');
    const modal = make('dialog', 'photo');
    const picture = make('img');
    picture.src = link.href;
    picture.alt = source.alt;
    const close = make('button', 'btn line', 'Close');
    close.addEventListener('click', () => modal.close());
    modal.setAttribute('aria-label', source.alt || 'Photograph');
    modal.append(picture, make('p', '', link.dataset.caption || source.alt), close);
    modal.addEventListener('click', e => { if (e.target === modal) modal.close(); });
    modal.addEventListener('close', () => { modal.remove(); link.focus(); });
    document.body.append(modal);
    modal.showModal();
  });
}

// Toast messages
for (const toast of document.querySelectorAll('.toast')) {
  const close = () => toast.remove();
  toast.querySelector('button').addEventListener('click', close);
  if (!toast.classList.contains('error')) setTimeout(close, 9000);
}

// Ask before destructive actions, then stop double submission
function confirmDialog(message, action) {
  return new Promise(resolve => {
    const modal = make('dialog');
    const row = make('div', 'actions');
    const no = make('button', 'btn line', 'Cancel'), yes = make('button', 'btn danger', action);
    no.addEventListener('click', () => modal.close('no'));
    yes.addEventListener('click', () => modal.close('yes'));
    row.append(no, yes);
    modal.append(make('h2', '', 'Please confirm'), make('p', '', message), row);
    modal.addEventListener('close', () => { modal.remove(); resolve(modal.returnValue === 'yes'); });
    document.body.append(modal);
    modal.showModal();
  });
}
for (const form of document.querySelectorAll('form[method="post" i]')) {
  form.addEventListener('submit', async event => {
    if (form.dataset.submitting) { event.preventDefault(); return; }
    if (form.dataset.confirm && !form.dataset.agreed) {
      event.preventDefault();
      const submitter = event.submitter;
      if (await confirmDialog(form.dataset.confirm, form.dataset.confirmAction || 'Continue')) {
        form.dataset.agreed = '1';
        form.requestSubmit(submitter);
      }
      return;
    }
    form.dataset.submitting = 'true';
    form.setAttribute('aria-busy', 'true');
    // Disable after the browser has read the form. A disabled button would lose its own name and value.
    const button = event.submitter;
    if (button) setTimeout(() => { button.disabled = true; button.dataset.pendingSubmit = '1'; });
  });
}
addEventListener('pageshow', () => {
  for (const form of document.querySelectorAll('form[data-submitting]')) {
    delete form.dataset.submitting;
    delete form.dataset.agreed;
    form.removeAttribute('aria-busy');
    for (const button of form.querySelectorAll('[data-pending-submit]')) button.disabled = false;
  }
});

// Small helpers
for (const control of document.querySelectorAll('[data-autosubmit]')) control.addEventListener('change', () => control.form.requestSubmit());
for (const button of document.querySelectorAll('[data-copy]')) {
  button.addEventListener('click', async () => {
    const field = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(field.value || field.textContent.trim());
      button.textContent = 'Copied';
    } catch {
      if (field.select) field.select();
      button.textContent = 'Press Ctrl+C to copy';
    }
  });
}
for (const button of document.querySelectorAll('[data-mark-all]')) {
  button.addEventListener('click', () => {
    for (const radio of document.querySelectorAll(`input[type=radio][value="${button.dataset.markAll}"]`)) radio.checked = true;
  });
}
