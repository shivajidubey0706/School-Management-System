// Small accessible SVG charts. Data arrives as JSON; every label is inserted as text.
const COLOURS = ['#2a5fc4', '#c98a1b'];
const W = 560, H = 230, PAD = {left: 46, right: 10, top: 12, bottom: 26};
const svg = (tag, attributes, parent) => {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  parent?.append(node);
  return node;
};
const html = (tag, className, text, parent) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  parent?.append(node);
  return node;
};
const compact = new Intl.NumberFormat('en-IN', {notation: 'compact', maximumFractionDigits: 1});
const full = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 1});

function niceStep(max) {
  const raw = max / 4, power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map(n => n * power).find(n => n >= raw);
}

function draw(box, data) {
  const unit = value => data.unit === '₹' ? '₹' + full.format(value) : full.format(value) + (data.unit || '');
  const series = data.series.filter((s, i) => i === 0 || s.values.some(Boolean));
  const caption = html('figcaption', '', data.title, box);
  if (data.note) html('small', '', data.note, caption);
  if (!series.some(s => s.values.some(Boolean))) {
    html('p', 'helptext', 'No records yet. This chart fills in as data is added.', box);
    return;
  }
  if (series.length > 1) {
    const legend = html('div', 'legend', undefined, box);
    series.forEach((s, i) => html('span', '', s.name, legend).style.setProperty('--c', COLOURS[i]));
  }
  let step = niceStep(Math.max(...series.flatMap(s => s.values)));
  if (data.unit !== '₹' && data.unit !== '%') step = Math.max(1, Math.ceil(step));
  let top = Math.ceil(Math.max(...series.flatMap(s => s.values)) / step) * step;
  if (data.unit === '%') { step = 25; top = 100; }
  const count = data.labels.length, band = (W - PAD.left - PAD.right) / count;
  const x = i => PAD.left + band * (i + 0.5), y = v => H - PAD.bottom - v / top * (H - PAD.top - PAD.bottom);
  const chart = svg('svg', {viewBox: `0 0 ${W} ${H}`, role: 'group', 'aria-label': data.title}, box);
  for (let value = 0; value <= top + step / 2; value += step) {
    svg('line', {x1: PAD.left, x2: W - PAD.right, y1: y(value), y2: y(value), class: value ? 'grid-line' : 'axis'}, chart);
    svg('text', {x: PAD.left - 8, y: y(value) + 4, 'text-anchor': 'end'}, chart).textContent = compact.format(value);
  }
  const every = Math.ceil(count / 7), room = Math.max(6, Math.floor(band * every / 7));
  const short = label => label.length > room ? label.slice(0, room - 1) + '…' : label;
  data.labels.forEach((label, i) => {
    if (i % every === 0) svg('text', {x: x(i), y: H - 6, 'text-anchor': 'middle'}, chart).textContent = short(label);
  });
  if (data.kind === 'bar') {
    const width = Math.min(24, (band * 0.7 - 2 * (series.length - 1)) / series.length);
    const whole = width * series.length + 2 * (series.length - 1);
    series.forEach((s, k) => s.values.forEach((value, i) => {
      if (!value) return;
      const left = x(i) - whole / 2 + k * (width + 2), height = y(0) - y(value), r = Math.min(4, height, width / 2);
      svg('path', {fill: COLOURS[k], d: `M${left},${y(0)}v${r - height}q0,${-r} ${r},${-r}h${width - 2 * r}q${r},0 ${r},${r}v${height - r}z`}, chart);
    }));
  } else {
    series.forEach((s, k) => {
      svg('polyline', {points: s.values.map((v, i) => `${x(i)},${y(v)}`).join(' '), fill: 'none', stroke: COLOURS[k], 'stroke-width': 2, 'stroke-linejoin': 'round'}, chart);
      const last = s.values.length - 1;
      svg('circle', {cx: x(last), cy: y(s.values[last]), r: 4, fill: COLOURS[k], stroke: '#fff', 'stroke-width': 2}, chart);
    });
  }
  const guide = svg('line', {y1: PAD.top, y2: H - PAD.bottom, class: 'axis', visibility: 'hidden'}, chart);
  const tip = html('div', 'tip', '', box);
  tip.hidden = true;
  const hide = () => { tip.hidden = true; guide.setAttribute('visibility', 'hidden'); };
  data.labels.forEach((label, i) => {
    const text = [label, ...series.map(s => `${s.name}: ${unit(s.values[i])}`)].join('\n');
    const hit = svg('rect', {x: PAD.left + band * i, y: PAD.top, width: band, height: H - PAD.top - PAD.bottom, class: 'hit', tabindex: -1, role: 'img', 'aria-label': text}, chart);
    const show = () => {
      const area = chart.getBoundingClientRect(), outer = box.getBoundingClientRect(), scale = area.width / W;
      tip.textContent = text;
      tip.hidden = false;
      tip.style.left = Math.min(Math.max(x(i) * scale + area.left - outer.left, 80), outer.width - 80) + 'px';
      tip.style.top = y(Math.max(...series.map(s => s.values[i]))) * scale + area.top - outer.top + 'px';
      if (data.kind === 'line') { guide.setAttribute('x1', x(i)); guide.setAttribute('x2', x(i)); guide.setAttribute('visibility', 'visible'); }
    };
    for (const name of ['pointerenter', 'focus']) hit.addEventListener(name, show);
    for (const name of ['pointerleave', 'blur']) hit.addEventListener(name, hide);
  });
  // One tab stop per chart, then arrow keys move between points.
  const hits = [...chart.querySelectorAll('.hit')];
  hits[hits.length - 1].setAttribute('tabindex', 0);
  chart.addEventListener('keydown', event => {
    const move = {ArrowLeft: -1, ArrowRight: 1}[event.key], now = hits.indexOf(document.activeElement);
    if (!move || now < 0) return;
    event.preventDefault();
    const next = hits[Math.min(Math.max(now + move, 0), hits.length - 1)];
    hits[now].setAttribute('tabindex', -1);
    next.setAttribute('tabindex', 0);
    next.focus();
  });
  const details = html('details', '', undefined, box);
  html('summary', '', 'Show as table', details);
  const table = html('table', '', undefined, html('div', '', undefined, details));
  const head = html('tr', '', undefined, html('thead', '', undefined, table));
  [data.axis || 'Period', ...series.map(s => s.name)].forEach(name => html('th', '', name, head).scope = 'col');
  const body = html('tbody', '', undefined, table);
  data.labels.forEach((label, i) => {
    const row = html('tr', '', undefined, body);
    html('td', '', label, row);
    series.forEach(s => html('td', '', unit(s.values[i]), row));
  });
}

for (const source of document.querySelectorAll('script[data-charts], #charts, #visitor-charts, #login-charts')) {
  const target = document.querySelector(`[data-chart-source="${source.id}"]`);
  for (const data of JSON.parse(source.textContent)) draw(html('figure', 'chart', undefined, target), data);
}
