// Page controls, charts and state for the garage charging browser page.
// The replay model lives in model.mjs; a worker runs it off the main thread.

import {
  FIRST_EPOCH,
  WEEK_SECONDS,
  buildWeek,
  findWeeks,
  minimumWholeCableKw,
  parseGarage,
  replay,
  summarizeReplay,
} from './model.mjs';

const RULE_LABELS = {
  plug: 'Everyone at once',
  share: 'Share equally',
  first: 'First come, first served',
  leaving: 'Leaving first',
};
const RULE_EXPLANATIONS = {
  plug:
    'Everyone charges at full power on arrival; the cable limit is ignored, so this shows the peak.',
  share:
    'All parked cars get the same power; unused share from a slower charger goes to the others.',
  first:
    'The earliest arrival gets as much power as it can take, then the next car, and so on.',
  leaving:
    'The earliest departure gets as much power as it can take, then the next car, and so on.',
};
const BEST_KEY = 'ev-garage-limit-best';
const PLAY_MS = 20000;
const CHART = { width: 820, height: 190, left: 48, right: 12, top: 14, bottom: 24 };
const PLOT_WIDTH = CHART.width - CHART.left - CHART.right;
const PLOT_HEIGHT = CHART.height - CHART.top - CHART.bottom;
const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];
const LEAVING_FLOOR_MESSAGE =
  'No smaller whole number works with this rule. Even with perfect knowledge of the future, 19.2 kW is the floor.';

const els = {
  loadError: document.getElementById('load-error'),
  cable: document.getElementById('cable'),
  cableValue: document.getElementById('cable-value'),
  ruleButtons: Array.from(document.querySelectorAll('.rule-btn')),
  ruleExplain: document.getElementById('rule-explain'),
  working: document.getElementById('working'),
  statShort: document.getElementById('stat-short'),
  statWorst: document.getElementById('stat-worst'),
  statDelivered: document.getElementById('stat-delivered'),
  verdict: document.getElementById('verdict'),
  prevWeek: document.getElementById('prev-week'),
  nextWeek: document.getElementById('next-week'),
  weekTitle: document.getElementById('week-title'),
  hardestWeek: document.getElementById('hardest-week'),
  normalWeek: document.getElementById('normal-week'),
  play: document.getElementById('play'),
  powerChart: document.getElementById('power-chart'),
  carsChart: document.getElementById('cars-chart'),
  shortList: document.getElementById('short-list'),
  sessionInfo: document.getElementById('session-info'),
  bestLine: document.getElementById('best-line'),
  challengeResult: document.getElementById('challenge-result'),
  every11: document.getElementById('every-11'),
  extraEnergy: document.getElementById('extra-energy'),
  whatIfWarning: document.getElementById('whatif-warning'),
};

const state = {
  garage: null,
  weeks: null,
  size: 24,
  rule: 'share',
  whatIf: { every11: false, energyFactor: 1 },
  weekIndex: 0,
  summary: null,
  week: null,
  leavingMin: null,
  best: loadBest(),
  playerSet: false,
  reqSeq: 0,
  busy: false,
  pendingReplay: null,
  pendingWeek: null,
  latestReplayId: 0,
  latestWeekId: 0,
  worker: null,
  localResult: null,
  cursor: null,
  playing: false,
  raf: 0,
  playStartTime: 0,
  playStartOffset: 0,
  barNodes: [],
  sessionByIndex: new Map(),
};

function loadBest() {
  try {
    const raw = window.localStorage.getItem(BEST_KEY);
    if (raw === null) return null;
    const value = JSON.parse(raw);
    const size = Number(value.size);
    const rule = String(value.rule);
    if (
      Number.isInteger(size) &&
      size >= 8 &&
      size <= 70 &&
      ['share', 'first', 'leaving'].includes(rule)
    ) {
      return { size, rule };
    }
  } catch (error) {
    // Ignore unavailable or blocked local storage.
  }
  return null;
}

function saveBest() {
  try {
    window.localStorage.setItem(BEST_KEY, JSON.stringify(state.best));
  } catch (error) {
    // Ignore unavailable or blocked local storage.
  }
}

function formatInt(value) {
  return String(Math.round(value)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

function escapeAttr(text) {
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function utcDate(seconds) {
  return new Date(FIRST_EPOCH + seconds * 1000);
}

function formatDateTime(seconds) {
  const date = utcDate(seconds);
  const hh = String(date.getUTCHours()).padStart(2, '0');
  const mm = String(date.getUTCMinutes()).padStart(2, '0');
  return `${WEEKDAYS[date.getUTCDay()]} ${date.getUTCDate()} ${
    MONTHS[date.getUTCMonth()]
  } ${date.getUTCFullYear()}, ${hh}:${mm}`;
}

function formatWeekRange(startSec, endSec) {
  const start = utcDate(startSec);
  const end = utcDate(endSec - 86400);
  const startMonth = MONTHS[start.getUTCMonth()];
  const endMonth = MONTHS[end.getUTCMonth()];
  if (start.getUTCFullYear() === end.getUTCFullYear()) {
    if (start.getUTCMonth() === end.getUTCMonth()) {
      return `${start.getUTCDate()}–${end.getUTCDate()} ${startMonth} ${start.getUTCFullYear()}`;
    }
    return `${start.getUTCDate()} ${startMonth} – ${end.getUTCDate()} ${endMonth} ${start.getUTCFullYear()}`;
  }
  return `${start.getUTCDate()} ${startMonth} ${start.getUTCFullYear()} – ${end.getUTCDate()} ${endMonth} ${end.getUTCFullYear()}`;
}

function isWhatIf() {
  return state.whatIf.every11 || Math.abs(state.whatIf.energyFactor - 1) > 1e-12;
}

function currentOptions() {
  return {
    everyCar11kw: state.whatIf.every11,
    energyFactor: state.whatIf.energyFactor,
  };
}

function showWorking() {
  els.working.hidden = false;
}

function hideWorkingIfIdle() {
  if (!state.busy && !state.pendingReplay && !state.pendingWeek) {
    els.working.hidden = true;
  }
}

function postRequest(request) {
  if (state.worker) {
    state.worker.postMessage(request);
    return;
  }
  window.setTimeout(() => {
    try {
      if (request.type === 'replay') {
        const result = replay(
          state.garage,
          request.size,
          request.rule,
          request.options,
        );
        state.localResult = result;
        if (request.needLeavingMin && state.leavingMin === null) {
          state.leavingMin = minimumWholeCableKw(state.garage, 'leaving', {});
        }
        const week = buildWeek(state.garage, result, request.weekIndex);
        handleMessage({
          type: 'replay',
          id: request.id,
          summary: summarizeReplay(result),
          week,
          leavingMin: state.leavingMin,
        });
      } else if (request.type === 'week') {
        if (!state.localResult) throw new Error('no replay is ready yet');
        const week = buildWeek(state.garage, state.localResult, request.weekIndex);
        handleMessage({ type: 'week', id: request.id, week });
      }
    } catch (error) {
      handleMessage({
        type: 'error',
        id: request.id,
        message: error instanceof Error ? error.message : String(error),
      });
    }
  }, 0);
}

function dispatchRequest(request) {
  state.busy = true;
  showWorking();
  postRequest(request);
}

function requestReplay() {
  const request = {
    type: 'replay',
    id: ++state.reqSeq,
    size: state.size,
    rule: state.rule,
    options: currentOptions(),
    weekIndex: state.weekIndex,
    needLeavingMin: state.rule === 'leaving' && !isWhatIf(),
  };
  state.latestReplayId = request.id;
  state.latestWeekId = request.id;
  if (state.busy) {
    state.pendingReplay = request;
    state.pendingWeek = null;
    showWorking();
  } else {
    dispatchRequest(request);
  }
}

function requestWeek() {
  if (!state.weeks) return;
  const request = {
    type: 'week',
    id: ++state.reqSeq,
    weekIndex: state.weekIndex,
  };
  state.latestWeekId = request.id;
  if (state.busy) {
    if (state.pendingReplay) {
      state.pendingReplay.weekIndex = state.weekIndex;
    } else {
      state.pendingWeek = request;
    }
    showWorking();
    return;
  }
  dispatchRequest(request);
}

function handleMessage(message) {
  state.busy = false;
  if (message.type === 'error') {
    state.pendingReplay = null;
    state.pendingWeek = null;
    els.working.hidden = true;
    showFatal(`Calculation failed (${message.message}).`);
    return;
  }
  if (message.type === 'replay') {
    if (message.id === state.latestReplayId) {
      if (message.leavingMin !== null && message.leavingMin !== undefined) {
        state.leavingMin = message.leavingMin;
      }
      applyReplay(message);
    }
  } else if (message.type === 'week') {
    if (message.id === state.latestWeekId && !state.pendingReplay) {
      applyWeek(message.week);
    }
  }
  if (state.pendingReplay) {
    const request = state.pendingReplay;
    state.pendingReplay = null;
    state.pendingWeek = null;
    dispatchRequest(request);
    return;
  }
  if (state.pendingWeek) {
    const request = state.pendingWeek;
    state.pendingWeek = null;
    dispatchRequest(request);
    return;
  }
  hideWorkingIfIdle();
}

function applyReplay(message) {
  stopAnimation(true);
  state.summary = message.summary;
  state.week = message.week;
  if (state.playerSet) {
    if (!isWhatIf() && state.rule !== 'plug' && message.summary.shortCount === 0) {
      if (!state.best || state.size < state.best.size) {
        state.best = { size: state.size, rule: state.rule };
        saveBest();
      }
    }
    state.playerSet = false;
  }
  updateResult();
  renderWeek();
  updateChallenge();
}

function applyWeek(week) {
  stopAnimation(true);
  state.week = week;
  state.cursor = null;
  renderWeek();
}

function updateResult() {
  const summary = state.summary;
  if (!summary) return;
  els.statShort.textContent = `${formatInt(summary.shortCount)} of ${formatInt(
    summary.sessionCount,
  )}`;
  els.statWorst.textContent = summary.worstMissingKwh.toFixed(2);
  els.statDelivered.textContent = summary.deliveredPct.toFixed(2);
  if (state.rule === 'plug') {
    const peak = summary.peakKw;
    els.verdict.textContent =
      peak > state.size + 1e-6
        ? `Peak ${peak.toFixed(1)} kW: too much for a ${state.size} kW cable.`
        : `Peak ${peak.toFixed(1)} kW: fits a ${state.size} kW cable.`;
  } else if (summary.shortCount === 0) {
    els.verdict.textContent = 'Every car got its energy.';
  } else {
    const word = summary.shortCount === 1 ? 'session' : 'sessions';
    els.verdict.textContent = `${formatInt(summary.shortCount)} ${word} ended with too little.`;
  }
}

function updateChallenge() {
  if (state.best) {
    els.bestLine.textContent = `Your best: ${state.best.size} kW with ${
      RULE_LABELS[state.best.rule]
    }.`;
  } else {
    els.bestLine.textContent = 'Your best: none yet.';
  }
  const reachedMinimum =
    state.rule === 'leaving' &&
    !isWhatIf() &&
    state.summary !== null &&
    state.summary.shortCount === 0 &&
    state.leavingMin !== null &&
    state.size === state.leavingMin;
  els.challengeResult.textContent = reachedMinimum ? LEAVING_FLOOR_MESSAGE : '';
}

function updateRuleButtons() {
  for (const button of els.ruleButtons) {
    const active = button.dataset.rule === state.rule;
    button.setAttribute('aria-pressed', active ? 'true' : 'false');
  }
  els.ruleExplain.textContent = RULE_EXPLANATIONS[state.rule];
}

function updateWhatIfWarning() {
  els.whatIfWarning.hidden = !isWhatIf();
}

function niceAxis(maxValue) {
  const steps = [1, 2, 5, 10, 20, 25, 50, 100];
  let step = steps[steps.length - 1];
  for (const candidate of steps) {
    if (maxValue / candidate <= 4) {
      step = candidate;
      break;
    }
  }
  return { max: Math.ceil(maxValue / step) * step, step };
}

function renderPowerChart(week) {
  const maxValue = Math.max(state.size, week.plugPeakKw, week.peakKw, 1);
  const axis = niceAxis(maxValue);
  const x = (offset) =>
    CHART.left +
    (Math.max(0, Math.min(WEEK_SECONDS, offset)) / WEEK_SECONDS) * PLOT_WIDTH;
  const y = (kW) =>
    CHART.top + PLOT_HEIGHT - (Math.max(0, kW) / axis.max) * PLOT_HEIGHT;
  let svg = '';
  for (let value = 0; value <= axis.max + 1e-9; value += axis.step) {
    const yy = y(value);
    svg += `<line class="chart-grid" x1="${CHART.left}" y1="${yy.toFixed(
      2,
    )}" x2="${CHART.left + PLOT_WIDTH}" y2="${yy.toFixed(2)}"></line>`;
    svg += `<text class="chart-tick" x="${CHART.left - 6}" y="${(
      yy + 4
    ).toFixed(2)}" text-anchor="end">${Math.round(value)}</text>`;
  }
  svg += `<text class="chart-tick" x="4" y="${CHART.top + 4}">kW</text>`;
  for (let day = 0; day <= 7; day += 1) {
    const xx = x(day * 86400);
    const className = day === 0 || day === 7 ? 'chart-dayline' : 'chart-grid';
    svg += `<line class="${className}" x1="${xx.toFixed(2)}" y1="${
      CHART.top
    }" x2="${xx.toFixed(2)}" y2="${(CHART.top + PLOT_HEIGHT).toFixed(2)}"></line>`;
    if (day < 7) {
      const cx = x((day + 0.5) * 86400);
      svg += `<text class="chart-day" x="${cx.toFixed(
        2,
      )}" y="${CHART.height - 6}" text-anchor="middle">${DAY_NAMES[day]}</text>`;
    }
  }
  let area = `M ${x(0).toFixed(2)} ${y(0).toFixed(2)}`;
  for (const [start, end, value] of week.steps) {
    area += ` L ${x(start).toFixed(2)} ${y(value).toFixed(2)} L ${x(end).toFixed(
      2,
    )} ${y(value).toFixed(2)}`;
  }
  area += ` L ${x(WEEK_SECONDS).toFixed(2)} ${y(0).toFixed(2)} Z`;
  svg += `<path class="power-area" d="${area}"></path>`;
  let plug = '';
  week.plugSteps.forEach(([start, end, value], index) => {
    if (index === 0) {
      plug = `M ${x(start).toFixed(2)} ${y(value).toFixed(2)}`;
    } else {
      plug += ` L ${x(start).toFixed(2)} ${y(value).toFixed(2)}`;
    }
    plug += ` L ${x(end).toFixed(2)} ${y(value).toFixed(2)}`;
  });
  svg += `<path class="plug-outline" d="${plug}"></path>`;
  const cableY = y(state.size);
  svg += `<line class="cable-line" x1="${CHART.left}" y1="${cableY.toFixed(
    2,
  )}" x2="${CHART.left + PLOT_WIDTH}" y2="${cableY.toFixed(2)}"></line>`;
  svg += `<line class="cursor-line" x1="${CHART.left}" y1="${
    CHART.top
  }" x2="${CHART.left}" y2="${CHART.top + PLOT_HEIGHT}" style="display:none"></line>`;
  els.powerChart.innerHTML = svg;
  els.powerChart.setAttribute(
    'aria-label',
    `Garage power over the week. Total power peaks at ${week.peakKw.toFixed(
      1,
    )} kW with a ${state.size} kW cable; everyone at once peaks at ${week.plugPeakKw.toFixed(
      1,
    )} kW.`,
  );
}

function sessionAriaLabel(session, car) {
  let text =
    `Car ${car}. Arrived ${formatDateTime(session.arriveSec)}. ` +
    `Departed ${formatDateTime(session.leaveSec)}. ` +
    `Wanted ${session.energyKwh.toFixed(1)} kWh. ` +
    `Received ${session.deliveredKwh.toFixed(1)} kWh.`;
  if (session.short) {
    text += ` ${session.missingKwh.toFixed(1)} kWh missing.`;
  }
  return text;
}

/** Charge level (0 at the bottom, full at the top) against time inside one bar. */
function levelPath(session) {
  const width = Math.max(session.clipEnd - session.clipStart, 1);
  let d = 'M 0 100';
  let x = 0;
  for (const [time, kwh] of session.chargePoints) {
    x = Math.min(100, Math.max(0, ((time - session.clipStart) / width) * 100));
    const level = session.energyKwh > 0 ? Math.min(1, kwh / session.energyKwh) : 1;
    d += ` L ${x.toFixed(2)} ${(100 - 100 * level).toFixed(2)}`;
  }
  return `${d} L ${x.toFixed(2)} 100 Z`;
}

function renderShortList(week) {
  const short = week.sessions
    .filter((session) => session.short)
    .sort((a, b) => b.missingKwh - a.missingKwh);
  if (short.length === 0) {
    els.shortList.textContent = 'No car was left short this week.';
    return;
  }
  const shown = short.slice(0, 6).map((session) => {
    const day = WEEKDAYS[utcDate(session.leaveSec).getUTCDay()];
    return `Car ${session.car} (${day}) ${session.missingKwh.toFixed(1)} kWh`;
  });
  const more = short.length > 6 ? `, and ${short.length - 6} more` : '';
  els.shortList.textContent = `Left short this week, largest first: ${shown.join(', ')}${more}.`;
}

function renderCars(week) {
  const byCar = Array.from({ length: state.garage.cars }, (_, index) => ({
    car: index + 1,
    sessions: [],
  }));
  for (const session of week.sessions) {
    byCar[session.car - 1].sessions.push(session);
  }
  for (const entry of byCar) {
    entry.sessions.sort(
      (a, b) => a.clipStart - b.clipStart || a.index - b.index,
    );
  }
  state.sessionByIndex = new Map(
    week.sessions.map((session) => [session.index, session]),
  );
  state.barNodes = [];
  let html = '';
  for (const entry of byCar) {
    html += `<div class="car-row"><div class="car-label">Car ${entry.car}</div><div class="car-track">`;
    for (const session of entry.sessions) {
      const leftPct = (session.clipStart / WEEK_SECONDS) * 100;
      const widthPct = Math.max(
        ((session.clipEnd - session.clipStart) / WEEK_SECONDS) * 100,
        0.25,
      );
      const label = sessionAriaLabel(session, entry.car);
      html += `<button type="button" class="session-bar${
        session.short ? ' is-short' : ''
      }" data-index="${session.index}" style="left:${leftPct.toFixed(
        3,
      )}%;width:${widthPct.toFixed(3)}%" aria-label="${escapeAttr(label)}">` +
        `<span class="bar-track"><svg class="bar-level" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d="${levelPath(
          session,
        )}"></path></svg></span>${
          session.short ? '<span class="bang" aria-hidden="true">!</span>' : ''
        }</button>`;
    }
    html += '</div></div>';
  }
  els.carsChart.innerHTML = html;
  renderShortList(week);
  for (const bar of els.carsChart.querySelectorAll('.session-bar')) {
    const index = Number(bar.dataset.index);
    const session = state.sessionByIndex.get(index);
    state.barNodes.push({
      level: bar.querySelector('.bar-level'),
      session,
    });
    const show = () => showSessionInfo(index);
    bar.addEventListener('focus', show);
    bar.addEventListener('click', show);
  }
}

function showSessionInfo(index) {
  const session = state.sessionByIndex.get(index);
  if (!session) return;
  els.sessionInfo.textContent = sessionAriaLabel(session, session.car);
}

function updateCursorVisual() {
  const line = els.powerChart.querySelector('.cursor-line');
  if (!line) return;
  if (state.cursor === null) {
    line.style.display = 'none';
    return;
  }
  line.style.display = '';
  const x =
    CHART.left +
    (Math.max(0, Math.min(WEEK_SECONDS, state.cursor)) / WEEK_SECONDS) *
      PLOT_WIDTH;
  line.setAttribute('x1', x.toFixed(2));
  line.setAttribute('x2', x.toFixed(2));
}

function updateBarFills() {
  for (const { level, session } of state.barNodes) {
    if (state.cursor === null) {
      level.style.clipPath = '';
      continue;
    }
    const width = Math.max(session.clipEnd - session.clipStart, 1);
    const done = Math.min(1, Math.max(0, (state.cursor - session.clipStart) / width));
    level.style.clipPath = `inset(0 ${((1 - done) * 100).toFixed(2)}% 0 0)`;
  }
}

function updateCursorAndBars() {
  updateCursorVisual();
  updateBarFills();
}

function renderWeek() {
  if (!state.week || !state.garage) return;
  const week = state.week;
  els.weekTitle.textContent = `Week of ${formatWeekRange(
    week.startSec,
    week.endSec,
  )}`;
  els.prevWeek.disabled = state.weekIndex <= 0;
  els.nextWeek.disabled = state.weekIndex >= state.weeks.count - 1;
  renderPowerChart(week);
  renderCars(week);
  updateCursorAndBars();
}

function prefersReducedMotion() {
  return (
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

function playTick(now) {
  if (!state.playing) return;
  const offset =
    state.playStartOffset +
    ((now - state.playStartTime) / PLAY_MS) * WEEK_SECONDS;
  if (offset >= WEEK_SECONDS) {
    state.cursor = WEEK_SECONDS;
    state.playing = false;
    state.raf = 0;
    els.play.textContent = 'Play';
    updateCursorAndBars();
    return;
  }
  state.cursor = offset;
  updateCursorAndBars();
  state.raf = requestAnimationFrame(playTick);
}

function pausePlay() {
  if (!state.playing) return;
  if (state.raf) {
    cancelAnimationFrame(state.raf);
    state.raf = 0;
  }
  state.playing = false;
  els.play.textContent = 'Play';
}

function stopAnimation(resetCursor = true) {
  if (state.raf) {
    cancelAnimationFrame(state.raf);
    state.raf = 0;
  }
  state.playing = false;
  els.play.textContent = 'Play';
  if (resetCursor) {
    state.cursor = null;
    if (state.week) updateCursorAndBars();
  }
}

function startOrPausePlay() {
  if (!state.week) return;
  if (state.playing) {
    pausePlay();
    return;
  }
  if (prefersReducedMotion()) {
    stopAnimation(false);
    state.cursor = WEEK_SECONDS;
    els.play.textContent = 'Play';
    updateCursorAndBars();
    return;
  }
  const startOffset =
    state.cursor !== null && state.cursor > 0 && state.cursor < WEEK_SECONDS
      ? state.cursor
      : 0;
  state.playing = true;
  state.playStartTime = performance.now();
  state.playStartOffset = startOffset;
  state.cursor = startOffset;
  els.play.textContent = 'Pause';
  updateCursorAndBars();
  state.raf = requestAnimationFrame(playTick);
}

function goToWeek(index) {
  if (!state.weeks) return;
  if (index < 0 || index >= state.weeks.count) return;
  if (index === state.weekIndex && state.week) return;
  state.weekIndex = index;
  stopAnimation(true);
  requestWeek();
}

function handleWhatIfChange() {
  state.playerSet = false;
  updateWhatIfWarning();
  stopAnimation(true);
  requestReplay();
}

function bindControls() {
  els.cable.addEventListener('input', () => {
    state.size = Number(els.cable.value);
    els.cableValue.textContent = `${state.size} kW`;
    state.playerSet = true;
    requestReplay();
  });
  for (const button of els.ruleButtons) {
    button.addEventListener('click', () => {
      const rule = button.dataset.rule;
      if (!RULE_EXPLANATIONS[rule]) return;
      state.rule = rule;
      updateRuleButtons();
      state.playerSet = true;
      requestReplay();
    });
  }
  els.every11.addEventListener('change', () => {
    state.whatIf.every11 = els.every11.checked;
    handleWhatIfChange();
  });
  els.extraEnergy.addEventListener('change', () => {
    state.whatIf.energyFactor = els.extraEnergy.checked ? 1.5 : 1;
    handleWhatIfChange();
  });
  els.prevWeek.addEventListener('click', () => goToWeek(state.weekIndex - 1));
  els.nextWeek.addEventListener('click', () => goToWeek(state.weekIndex + 1));
  els.hardestWeek.addEventListener('click', () => {
    if (state.weeks) goToWeek(state.weeks.hardestWeek);
  });
  els.normalWeek.addEventListener('click', () => {
    if (state.weeks) goToWeek(state.weeks.normalWeek);
  });
  els.play.addEventListener('click', startOrPausePlay);
}

function showFatal(message) {
  els.loadError.hidden = false;
  els.loadError.textContent = message;
}

function createWorker() {
  if (typeof Worker !== 'function') return null;
  try {
    const worker = new Worker(new URL('./worker.mjs', import.meta.url), {
      type: 'module',
    });
    worker.onmessage = (event) => handleMessage(event.data);
    worker.onerror = () => {
      state.busy = false;
      state.pendingReplay = null;
      state.pendingWeek = null;
      els.working.hidden = true;
      showFatal('The calculation worker failed to load. Serve this folder over HTTP.');
    };
    return worker;
  } catch (error) {
    return null;
  }
}

async function init() {
  try {
    const response = await fetch(new URL('../garage.json', import.meta.url));
    if (!response.ok) throw new Error(`garage.json: HTTP ${response.status}`);
    const data = await response.json();
    state.garage = parseGarage(data);
    state.weeks = findWeeks(state.garage);
    state.weekIndex = state.weeks.hardestWeek;
    state.best = loadBest();
    state.worker = createWorker();
    if (state.worker) {
      state.worker.postMessage({ type: 'init', data });
    }
    bindControls();
    updateRuleButtons();
    updateWhatIfWarning();
    updateChallenge();
    els.cable.value = String(state.size);
    els.cableValue.textContent = `${state.size} kW`;
    requestReplay();
  } catch (error) {
    showFatal(
      `Could not load the garage data (${error.message}). Serve this folder over HTTP ` +
        'so the page can fetch garage.json; opening index.html directly from disk usually ' +
        'blocks it.',
    );
    for (const element of document.querySelectorAll('input, button')) {
      element.disabled = true;
    }
  }
}

init();
