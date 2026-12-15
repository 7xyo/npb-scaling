"""Offline report markup and browser-side chart rendering."""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; script-src 'sha256-$script_hash'; style-src 'unsafe-inline'">
<title>NPB Scaling Report</title>
<style>
:root { color-scheme: light dark; font: 16px/1.5 system-ui,sans-serif; --primary: #1464b2;
        --secondary: #a94312; --grid: #75808c60; --surface: #eef3f9; --ink: #182436;
        --bg: #fff; --subtle: #4f6175; }
@media (prefers-color-scheme: dark) {
  :root { --primary: #84bcff; --secondary: #ffa77d; --surface: #202a37;
          --ink: #ebf0f6; --bg: #111821; --subtle: #b2bfce; }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); }
main { max-width: 66rem; margin: auto; padding: clamp(1rem,4vw,3rem); }
header, section { margin-bottom: 1.6rem; }
h1 { font-size: clamp(1.9rem,4vw,2.7rem); line-height: 1.1; margin: 0 0 .65rem; }
h2 { font-size: 1.2rem; margin: 0 0 .6rem; }
p { margin: .35rem 0 .8rem; }
#notice { padding: .8rem 1rem; border-inline-start: .28rem solid var(--secondary);
          border-radius: .25rem; background: var(--surface); }
.controls, #legend { display: flex; flex-wrap: wrap; gap: .55rem 1.4rem; margin: 1rem 0; }
label { display: flex; gap: .35rem; flex-direction: column; font-weight: 650; }
select { padding: .45rem; border-radius: .35rem; font: inherit; color: inherit;
         background: var(--bg); border: 1px solid var(--subtle); }
figure { margin: 0; padding: .8rem; border: 1px solid var(--grid); border-radius: .55rem; }
canvas { display: block; width: 100%; height: clamp(17rem,43vw,24rem); }
figcaption { padding: .4rem; color: var(--subtle); }
#point { min-height: 1.5em; margin: .35rem 0; }
#legend { margin: .35rem .4rem; }
.swatch { font-weight: 650; }
.swatch:first-child { color: var(--primary); }
.swatch:nth-child(2) { color: var(--secondary); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
caption { text-align: left; margin-bottom: .4rem; color: var(--subtle); }
th, td { border-bottom: 1px solid var(--grid); padding: .5rem; text-align: start; white-space: nowrap; }
thead { background: var(--surface); }
#runs { padding-left: 1.45rem; overflow-wrap: anywhere; }
#runs li + li { margin-top: .6rem; }
details { margin-top: 1rem; }
summary { cursor: pointer; }
</style>
</head>
<body>
<main>
<header>
  <h1>NPB Scaling Report</h1>
  <p id="intro"></p>
  <p id="notice"></p>
  <noscript>Enable JavaScript to view the chart and measurements in this local report.</noscript>
</header>
<section aria-label="Scaling chart">
  <div class="controls">
    <label>Experiment <select id="scenario"></select></label>
    <label>Metric <select id="metric"></select></label>
    <label>Inspect cores <select id="cores"></select></label>
  </div>
  <figure>
    <div id="legend" aria-label="Chart legend"></div>
    <canvas id="plot" role="img" aria-label="Scaling chart" aria-describedby="chart-note"></canvas>
    <figcaption id="chart-note"></figcaption>
  </figure>
  <p id="point" aria-live="polite"></p>
</section>
<section>
  <h2>Measurements</h2>
  <div class="table-wrap">
    <table>
      <caption>SD is the sample standard deviation. CV is SD divided by mean time.
      Warnings flag fewer than three samples or CV above 5%. All readings are kept.</caption>
      <thead id="columns"></thead>
      <tbody id="rows"></tbody>
    </table>
  </div>
</section>
<section>
  <h2>Experiment details</h2>
  <ol id="runs"></ol>
  <details id="skipped" hidden>
    <summary>Experiments omitted from comparison</summary>
    <ul id="omitted"></ul>
  </details>
</section>
</main>
<script id="report-data" type="application/json">$data</script>
<script>$script</script>
</body>
</html>
"""

SCRIPT = r"""'use strict';
const byId = id => document.getElementById(id);
const report = JSON.parse(byId('report-data').textContent);
const scenario = byId('scenario');
const metric = byId('metric');
const corePicker = byId('cores');
const canvas = byId('plot');
const context = canvas.getContext('2d');
const metrics = {
  Mean_Time_sec: ['Mean time (s)', 's'],
  Median_Time_sec: ['Median time (s)', 's'],
  Speedup: ['Strong-scaling speedup (×)', '×'],
  Efficiency_pct: ['Efficiency (%)', '%'],
  Mean_Mops_total: ['Throughput (Mop/s)', 'Mop/s']
};
const number = value => value === null ? '—' : Number(value.toPrecision(5)).toLocaleString();
const activeCase = () => report.cases[Number(scenario.value)];
const label = (run, index) => (index + 1) + '. ' + run.system;
let xPositions = [];

function add(parent, tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
}
function option(select, value, text) {
  add(select, 'option', text).value = value;
}
const comparison = report.cases[0].series.length === 2;
byId('intro').textContent = comparison
  ? 'Compare matching benchmark workloads at the same core counts.'
  : 'Explore verified benchmark measurements across core counts.';
const notice = report.functional
  ? 'Compatibility check. These runs are for validating the program. Use controlled native runs to compare operating-system performance.'
  : 'Timings reflect each recorded environment. Use the same hardware, power settings and repeat counts for a controlled operating-system comparison.';
byId('skipped').hidden = report.omitted.length === 0;
report.omitted.forEach(reason => add(byId('omitted'), 'li', reason));
report.cases.forEach((item, index) => option(scenario, index, item.name));

function renderCase() {
  const item = activeCase();
  const battery = item.series.some(run => run.power.includes('battery'));
  const warnings = item.series.some(run => run.summary.some(row => row.Timing_warnings));
  byId('notice').textContent = notice
    + (battery ? ' Battery power detected. Repeat on AC for performance comparisons.' : '')
    + (warnings ? ' Check the timing warnings in Measurements before interpreting speedup.' : '');
  const previousMetric = metric.value;
  metric.replaceChildren();
  for (const [key, [title]] of Object.entries(metrics)) {
    if (key !== 'Speedup' || item.mode === 'strong') option(metric, key, title);
  }
  if (metrics[previousMetric] && (previousMetric !== 'Speedup' || item.mode === 'strong')) {
    metric.value = previousMetric;
  }
  corePicker.replaceChildren();
  item.counts.forEach(count => option(corePicker, count, count));
  byId('legend').replaceChildren();
  byId('runs').replaceChildren();
  item.series.forEach((run, index) => {
    add(byId('legend'), 'span', (index === 0 ? '● ' : '■ ') + label(run, index)).className = 'swatch';
    const detail = add(byId('runs'), 'li', '');
    add(detail, 'strong', run.system);
    add(detail, 'div', [run.cpu, run.architecture, run.version, run.compiler].filter(Boolean).join(' · '));
    const protocol = run.warmups == null ? '' : ' · ' + run.warmups + ' warm-up(s) per core count';
    const power = run.power.length ? ' · Power ' + run.power.join(' / ') : '';
    add(detail, 'div', run.id + ' · ' + run.finished + protocol + power);
  });
  const head = byId('columns');
  const body = byId('rows');
  head.replaceChildren();
  body.replaceChildren();
  const headers = ['Source', 'Cores', 'Problem size', 'Samples', 'Mean (s)', 'Median (s)',
                   'SD (s)', 'CV (%)', 'Timing warnings', 'Mop/s'];
  if (item.mode === 'strong') headers.push('Speedup');
  headers.push('Efficiency');
  if (comparison) headers.push('Elapsed vs source 1');
  const header = add(head, 'tr', '');
  headers.forEach(title => { add(header, 'th', title).scope = 'col'; });
  item.counts.forEach((count, point) => {
    const baseline = item.series[0].summary[point].Mean_Time_sec;
    item.series.forEach((run, index) => {
      const sample = run.summary[point];
      const row = add(body, 'tr', '');
      add(row, 'th', label(run, index)).scope = 'row';
      const values = [count, item.sizes[point], sample.Runs, number(sample.Mean_Time_sec),
                      number(sample.Median_Time_sec), number(sample.Std_Time_sec),
                      number(sample.CV_pct), sample.Timing_warnings || '—', number(sample.Mean_Mops_total)];
      if (item.mode === 'strong') values.push(number(sample.Speedup) + '×');
      values.push(number(sample.Efficiency_pct) + '%');
      if (comparison) values.push(number(sample.Mean_Time_sec / baseline) + '×');
      values.forEach(value => add(row, 'td', value));
    });
  });
  updateChart();
}

function updateChart() {
  const item = activeCase();
  const chosen = item.counts.indexOf(Number(corePicker.value));
  const [title, unit] = metrics[metric.value];
  canvas.setAttribute('aria-label', item.name + ' · ' + title);
  const ideal = metric.value === 'Speedup' ? item.counts : metric.value === 'Efficiency_pct'
    ? item.counts.map(() => 100) : null;
  byId('chart-note').textContent = title + ' by physical core count. Hover over the chart or use Inspect cores.'
    + (ideal ? ' The thin dashed line shows ideal scaling.' : '');
  byId('point').textContent = item.counts[chosen] + ' core(s) · ' + item.series.map((run, index) =>
    label(run, index) + ' ' + number(run.summary[chosen][metric.value]) + ' ' + unit).join('  |  ');
  if (!context) return;
  const bounds = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(bounds.width * ratio);
  canvas.height = Math.round(bounds.height * ratio);
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  const left = bounds.width < 400 ? 54 : 70;
  const right = bounds.width - 20;
  const top = 24;
  const bottom = bounds.height - 43;
  const countMin = item.counts[0];
  const countMax = item.counts.at(-1);
  xPositions = item.counts.map(count => countMax === countMin ? (left + right) / 2
    : left + (count - countMin) * (right - left) / (countMax - countMin));
  const max = item.series.reduce((best, run) => run.summary.reduce(
    (value, row) => Math.max(value, row[metric.value]), best), ideal ? Math.max(...ideal) : 0) * 1.08;
  const y = value => bottom - value * (bottom - top) / max;
  const css = getComputedStyle(document.documentElement);
  context.font = '12px system-ui';
  context.lineWidth = 1;
  context.textAlign = 'right';
  context.textBaseline = 'middle';
  context.strokeStyle = css.getPropertyValue('--grid').trim();
  context.fillStyle = css.getPropertyValue('--subtle').trim();
  for (let tick = 0; tick <= 4; tick++) {
    const value = max * tick / 4;
    const position = y(value);
    context.beginPath();
    context.moveTo(left, position);
    context.lineTo(right, position);
    context.stroke();
    context.fillText(Number(value).toPrecision(3), left - 7, position);
  }
  context.beginPath();
  context.moveTo(xPositions[chosen], top);
  context.lineTo(xPositions[chosen], bottom);
  context.setLineDash([3, 4]);
  context.stroke();
  context.setLineDash([]);
  context.textAlign = 'center';
  context.fillText('Physical cores', (left + right) / 2, bounds.height - 9);
  let lastTick = -Infinity;
  item.counts.forEach((count, index) => {
    if (xPositions[index] - lastTick < 28 && index !== chosen) return;
    context.fillText(count, xPositions[index], bottom + 15);
    lastTick = xPositions[index];
  });
  if (ideal) {
    context.strokeStyle = css.getPropertyValue('--subtle').trim();
    context.setLineDash([2, 4]);
    context.beginPath();
    context.moveTo(left, y(ideal[0]));
    context.lineTo(right, y(ideal.at(-1)));
    context.stroke();
    context.setLineDash([]);
  }
  item.series.forEach((run, index) => {
    const color = css.getPropertyValue(index === 0 ? '--primary' : '--secondary').trim();
    context.strokeStyle = context.fillStyle = color;
    context.lineWidth = 2.5;
    context.setLineDash(index === 0 ? [] : [6, 4]);
    context.beginPath();
    run.summary.forEach((row, point) => context[point === 0 ? 'moveTo' : 'lineTo'](
      xPositions[point], y(row[metric.value])));
    context.stroke();
    context.setLineDash([]);
    run.summary.forEach((row, point) => {
      const x = xPositions[point];
      const height = y(row[metric.value]);
      const size = point === chosen ? 5 : 3.5;
      context.beginPath();
      if (index === 0) context.arc(x, height, size, 0, Math.PI * 2);
      else context.rect(x - size, height - size, size * 2, size * 2);
      context.fill();
    });
  });
}
scenario.addEventListener('change', renderCase);
metric.addEventListener('change', updateChart);
corePicker.addEventListener('change', updateChart);
canvas.addEventListener('pointermove', event => {
  if (!xPositions.length) return;
  const x = event.clientX - canvas.getBoundingClientRect().left;
  const nearest = xPositions.reduce((best, value, index) =>
    Math.abs(value - x) < Math.abs(xPositions[best] - x) ? index : best, 0);
  if (corePicker.selectedIndex !== nearest) {
    corePicker.selectedIndex = nearest;
    updateChart();
  }
});
window.addEventListener('resize', updateChart);
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', updateChart);
renderCase();
"""
