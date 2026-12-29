// Pure model functions for the garage charging browser page.
// No DOM access here: every function can be tested in Node.

export const RULES = ['plug', 'share', 'first', 'leaving'];
export const SHORT_THRESHOLD_KWH = 0.1;
export const WEEK_SECONDS = 7 * 24 * 3600;
export const FIRST_EPOCH = Date.UTC(2018, 10, 12);
export const HALF_HOUR_SECONDS = 1800;

const TIME_EPS = 3.6e-9;
const REMAIN_EPS = 1e-9;
const ENERGY_EPS = 1e-12;

function validateRule(rule) {
  if (!RULES.includes(rule)) {
    throw new Error(`Unknown rule: ${rule}`);
  }
}

/** Unpack the compact garage JSON into typed arrays used by the model. */
export function parseGarage(data) {
  if (!data || !data.sessions) throw new Error('garage data is missing sessions');
  const raw = data.sessions;
  const count = raw.car.length;
  if (
    raw.arrive.length !== count ||
    raw.leave.length !== count ||
    raw.energy.length !== count
  ) {
    throw new Error('garage session arrays have different lengths');
  }
  const carPowerKw = (data.carPowerKw || []).map(Number);
  if (carPowerKw.length !== Number(data.cars)) {
    throw new Error('garage car power array does not match the car count');
  }
  const raised = new Map();
  for (const pair of data.raised || []) {
    raised.set(Number(pair[0]), Number(pair[1]));
  }
  const car = new Uint8Array(count);
  const arriveSec = new Float64Array(count);
  const leaveSec = new Float64Array(count);
  const energyKwh = new Float64Array(count);
  const powerKw = new Float64Array(count);
  for (let i = 0; i < count; i += 1) {
    const carNumber = Number(raw.car[i]);
    const arrive = Number(raw.arrive[i]);
    const leave = Number(raw.leave[i]);
    const energy = Number(raw.energy[i]) / 100;
    const power = raised.has(i) ? raised.get(i) : carPowerKw[carNumber - 1];
    if (
      !Number.isInteger(carNumber) ||
      carNumber < 1 ||
      carNumber > carPowerKw.length
    ) {
      throw new Error(`session ${i}: car number out of range`);
    }
    if (!Number.isFinite(arrive) || !Number.isFinite(leave) || leave <= arrive) {
      throw new Error(`session ${i}: invalid stay`);
    }
    if (!Number.isFinite(energy) || energy < 0 || !Number.isFinite(power) || power <= 0) {
      throw new Error(`session ${i}: invalid energy or power`);
    }
    car[i] = carNumber;
    arriveSec[i] = arrive;
    leaveSec[i] = leave;
    energyKwh[i] = energy;
    powerKw[i] = power;
  }
  const order = Array.from({ length: count }, (_, i) => i);
  order.sort(
    (a, b) =>
      arriveSec[a] - arriveSec[b] || leaveSec[a] - leaveSec[b] || a - b,
  );
  return {
    meta: data.meta || {},
    count,
    cars: carPowerKw.length,
    carPowerKw,
    raised,
    car,
    arriveSec,
    leaveSec,
    energyKwh,
    powerKw,
    sortedArrivals: order,
  };
}

/** Unpack the compact half-hourly building demand used by the page. */
export function parseBuilding(data) {
  if (!data || !Array.isArray(data.demand)) {
    throw new Error('building data is missing demand');
  }
  if (data.demand.length === 0) {
    throw new Error('building demand is empty');
  }
  const meta = data.meta || {};
  const rawFirst =
    data.first_half_hour ??
    meta.first_half_hour ??
    data.firstHalfHourSec ??
    meta.firstHalfHourSec ??
    0;
  const startSec = Number(rawFirst);
  if (!Number.isFinite(startSec)) {
    throw new Error('building first half hour must be finite');
  }
  const demandKw = new Float64Array(data.demand.length);
  let peakKw = 0;
  for (let i = 0; i < data.demand.length; i += 1) {
    const hundredths = Number(data.demand[i]);
    if (!Number.isFinite(hundredths) || hundredths < 0) {
      throw new Error(`building demand ${i}: invalid value`);
    }
    const value = hundredths / 100;
    demandKw[i] = value;
    if (value > peakKw) peakKw = value;
  }
  const endSec = startSec + demandKw.length * HALF_HOUR_SECONDS;
  return {
    meta,
    count: demandKw.length,
    firstHalfHourSec: startSec,
    startSec,
    endSec,
    demandKw,
    peakKw,
    credit: String(data.credit ?? meta.credit ?? ''),
    license: String(data.license ?? meta.license ?? ''),
    demandAt(timeSec) {
      if (!Number.isFinite(timeSec)) {
        throw new Error('time must be finite');
      }
      const index = Math.floor((timeSec - startSec) / HALF_HOUR_SECONDS + 1e-9);
      if (index < 0 || index >= demandKw.length) {
        throw new Error(`time ${timeSec} s is outside the building demand range`);
      }
      return demandKw[index];
    },
  };
}

function checkSessionsInBackground(garage, background) {
  if (
    !background ||
    !(background.demandKw instanceof Float64Array) ||
    !Number.isFinite(background.startSec) ||
    !Number.isFinite(background.endSec)
  ) {
    throw new Error('background must come from parseBuilding');
  }
  const tolerance = 1e-9 * 3600;
  for (let i = 0; i < garage.count; i += 1) {
    if (
      garage.arriveSec[i] < background.startSec - tolerance ||
      garage.leaveSec[i] > background.endSec + tolerance
    ) {
      throw new Error(`session ${i} lies outside the background range`);
    }
  }
}

function demandEvents(background) {
  const events = [];
  const values = background.demandKw;
  let previous = 0;
  for (let i = 0; i < values.length; i += 1) {
    const value = values[i];
    const at = background.startSec + i * HALF_HOUR_SECONDS;
    if (i === 0) {
      events.push([at, value]);
    } else if (value !== previous) {
      events.push([at, value - previous]);
    }
    previous = value;
  }
  if (previous !== 0) {
    events.push([background.endSec, -previous]);
  }
  return events;
}

function effectiveSessions(garage, options) {
  const everyCar11kw = Boolean(options.everyCar11kw);
  const energyFactor = Number(options.energyFactor ?? 1);
  if (!Number.isFinite(energyFactor) || energyFactor <= 0) {
    throw new Error('energyFactor must be positive');
  }
  const count = garage.count;
  const energyKwh = new Float64Array(count);
  const powerKw = new Float64Array(count);
  const changed = everyCar11kw || Math.abs(energyFactor - 1) > 1e-12;
  for (let i = 0; i < count; i += 1) {
    const power = everyCar11kw ? 11 : garage.powerKw[i];
    let energy = garage.energyKwh[i] * energyFactor;
    if (changed) {
      const stayHours = (garage.leaveSec[i] - garage.arriveSec[i]) / 3600;
      const maximum = power * stayHours;
      if (energy > maximum) energy = maximum;
    }
    powerKw[i] = power;
    energyKwh[i] = energy;
  }
  return { energyKwh, powerKw };
}

function createEmptyDetail(garage, detail) {
  if (!detail) return { trace: [], segments: null };
  return {
    trace: [],
    segments: Array.from({ length: garage.count }, () => []),
  };
}

function pushInterval(list, start, end, value) {
  if (end <= start) return;
  const last = list[list.length - 1];
  if (
    last &&
    Math.abs(last[2] - value) <= 1e-10 &&
    Math.abs(last[1] - start) <= 1e-6
  ) {
    last[1] = end;
  } else {
    list.push([start, end, value]);
  }
}

function waterfill(activeList, capacity, power, draws) {
  const count = activeList.length;
  let sum = 0;
  for (let k = 0; k < count; k += 1) sum += power[activeList[k]];
  const total = Math.min(capacity, sum);
  const order = activeList.slice();
  order.sort((a, b) => power[a] - power[b] || a - b);
  let prefix = 0;
  for (let k = 0; k < count; k += 1) {
    const index = order[k];
    const level = (total - prefix) / (count - k);
    if (level <= power[index]) {
      for (let earlier = 0; earlier < k; earlier += 1) {
        const other = order[earlier];
        draws[other] = power[other];
      }
      for (let later = k; later < count; later += 1) {
        draws[order[later]] = level;
      }
      return;
    }
    draws[index] = power[index];
    prefix += power[index];
  }
}

function allocatePriority(order, capacity, power, draws) {
  let remaining = capacity;
  for (let k = 0; k < order.length; k += 1) {
    const index = order[k];
    const draw = Math.min(power[index], remaining);
    if (draw <= ENERGY_EPS) {
      draws[index] = 0;
      continue;
    }
    draws[index] = draw;
    remaining -= draw;
    if (remaining <= ENERGY_EPS) break;
  }
}

function plugReplay(garage, energyKwh, powerKw, detail, background = null) {
  const count = garage.count;
  const events = [];
  const details = detail ? Array.from({ length: count }, () => []) : null;
  const deliveredKwh = new Float64Array(count);
  const missingKwh = new Float64Array(count);
  const short = new Uint8Array(count);
  let totalRequested = 0;
  for (let i = 0; i < count; i += 1) {
    const energy = energyKwh[i];
    deliveredKwh[i] = energy;
    totalRequested += energy;
    if (energy <= 0) continue;
    const power = powerKw[i];
    const start = garage.arriveSec[i];
    const end = Math.min(garage.leaveSec[i], start + (energy / power) * 3600);
    if (end <= start) continue;
    events.push([start, power]);
    events.push([end, -power]);
    if (detail) details[i].push([start, end, power]);
  }
  if (background) {
    events.push(...demandEvents(background));
  }
  events.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const trace = [];
  let current = 0;
  let peak = 0;
  let index = 0;
  let previousTime = events.length ? events[0][0] : 0;
  while (index < events.length) {
    const time = events[index][0];
    if (detail && time > previousTime && current > 0) {
      pushInterval(trace, previousTime, time, current);
    }
    while (index < events.length && events[index][0] === time) {
      current += events[index][1];
      if (current > peak) peak = current;
      index += 1;
    }
    previousTime = time;
  }
  return {
    rule: 'plug',
    connectionKw: null,
    sessionCount: count,
    deliveredKwh,
    missingKwh,
    short,
    shortCount: 0,
    worstMissingKwh: 0,
    missedEnergyKwh: 0,
    totalRequestedKwh: totalRequested,
    deliveredPct: 100,
    peakKw: peak,
    energyKwh,
    powerKw,
    trace,
    segments: details,
    background,
  };
}

/**
 * Replay all sessions with an exact event-driven model matching garage.py.
 *
 * Rules are ``plug`` (everyone at once, no connection limit), ``share``,
 * ``first`` and ``leaving``. Options support the two what-if switches. With
 * ``detail`` true (the default) the result also carries the total power
 * trace and each session's positive-power segments, in seconds and kW.
 */
export function replay(garage, connectionKw, rule = 'share', options = {}) {
  validateRule(rule);
  const detail = options.detail !== false;
  const background = options.background || null;
  if (background) {
    checkSessionsInBackground(garage, background);
  }
  const { energyKwh, powerKw } = effectiveSessions(garage, options);
  if (rule === 'plug') {
    return plugReplay(garage, energyKwh, powerKw, detail, background);
  }
  if (!Number.isFinite(connectionKw) || connectionKw <= 0) {
    throw new Error('connectionKw must be a finite positive number');
  }

  const count = garage.count;
  if (count === 0) {
    return {
      rule,
      connectionKw,
      sessionCount: 0,
      deliveredKwh: new Float64Array(0),
      missingKwh: new Float64Array(0),
      short: new Uint8Array(0),
      shortCount: 0,
      worstMissingKwh: 0,
      missedEnergyKwh: 0,
      totalRequestedKwh: 0,
      deliveredPct: 0,
      peakKw: 0,
      energyKwh,
      powerKw,
      trace: [],
      segments: detail ? [] : null,
      background,
    };
  }

  const arrive = garage.arriveSec;
  const leave = garage.leaveSec;
  const remain = Float64Array.from(energyKwh);
  const delivered = new Float64Array(count);
  const draws = new Float64Array(count);
  const { trace, segments } = createEmptyDetail(garage, detail);
  const arrivals = garage.sortedArrivals;
  const active = new Set();
  let nextArrival = 0;
  let time = arrive[arrivals[0]];
  let peak = 0;

  while (nextArrival < count || active.size > 0) {
    while (
      nextArrival < count &&
      arrive[arrivals[nextArrival]] <= time + TIME_EPS
    ) {
      const index = arrivals[nextArrival];
      if (remain[index] > REMAIN_EPS) active.add(index);
      nextArrival += 1;
    }
    for (const index of active) {
      if (leave[index] <= time + TIME_EPS || remain[index] <= REMAIN_EPS) {
        active.delete(index);
      }
    }
    const activeList = Array.from(active);
    for (let k = 0; k < activeList.length; k += 1) draws[activeList[k]] = 0;
    if (activeList.length > 0) {
      let capacity = connectionKw;
      if (background) {
        const slot = Math.floor(
          (time - background.startSec) / HALF_HOUR_SECONDS + 1e-9,
        );
        capacity = connectionKw - background.demandKw[slot];
        if (capacity < 0) capacity = 0;
      }
      if (rule === 'share') {
        waterfill(activeList, capacity, powerKw, draws);
      } else if (rule === 'first') {
        const order = activeList.slice();
        order.sort(
          (a, b) =>
            arrive[a] - arrive[b] || leave[a] - leave[b] || a - b,
        );
        allocatePriority(order, capacity, powerKw, draws);
      } else {
        const order = activeList.slice();
        order.sort(
          (a, b) =>
            leave[a] - leave[b] || arrive[a] - arrive[b] || a - b,
        );
        allocatePriority(order, capacity, powerKw, draws);
      }
    }
    let totalNow = 0;
    for (let k = 0; k < activeList.length; k += 1) {
      totalNow += draws[activeList[k]];
    }
    if (totalNow > peak) peak = totalNow;

    let nextTime =
      nextArrival < count ? arrive[arrivals[nextArrival]] : Infinity;
    for (let k = 0; k < activeList.length; k += 1) {
      const index = activeList[k];
      if (leave[index] < nextTime) nextTime = leave[index];
      const draw = draws[index];
      if (draw > 0) {
        const fillTime = time + (remain[index] / draw) * 3600;
        if (fillTime < nextTime) nextTime = fillTime;
      }
    }
    if (background && activeList.length > 0) {
      const step = (time - background.startSec) / HALF_HOUR_SECONDS;
      const border =
        background.startSec +
        (Math.floor(step + 1e-9) + 1) * HALF_HOUR_SECONDS;
      if (border < nextTime) nextTime = border;
    }
    if (!Number.isFinite(nextTime)) break;
    if (nextTime <= time) {
      nextTime =
        time +
        Math.max(Number.MIN_VALUE, Math.abs(time) * Number.EPSILON);
    }
    const delta = nextTime - time;
    if (delta > 0) {
      if (detail) {
        if (totalNow > 0) pushInterval(trace, time, nextTime, totalNow);
        for (let k = 0; k < activeList.length; k += 1) {
          const index = activeList[k];
          const draw = draws[index];
          if (draw > 0) {
            pushInterval(segments[index], time, nextTime, draw);
          }
        }
      }
      for (let k = 0; k < activeList.length; k += 1) {
        const index = activeList[k];
        const draw = draws[index];
        if (draw > 0) {
          const amount = Math.min(
            remain[index],
            (draw * delta) / 3600,
          );
          remain[index] -= amount;
          delivered[index] += amount;
        }
      }
    }
    time = nextTime;
  }

  const missingKwh = new Float64Array(count);
  const short = new Uint8Array(count);
  let shortCount = 0;
  let worstMissing = 0;
  let missedEnergy = 0;
  let totalRequested = 0;
  for (let i = 0; i < count; i += 1) {
    const missing = Math.max(0, energyKwh[i] - delivered[i]);
    missingKwh[i] = missing;
    totalRequested += energyKwh[i];
    missedEnergy += missing;
    if (missing > worstMissing) worstMissing = missing;
    if (missing > SHORT_THRESHOLD_KWH) {
      short[i] = 1;
      shortCount += 1;
    }
  }
  const deliveredPct =
    totalRequested > 0
      ? 100 * (1 - missedEnergy / totalRequested)
      : 0;
  return {
    rule,
    connectionKw,
    sessionCount: count,
    deliveredKwh: delivered,
    missingKwh,
    short,
    shortCount,
    worstMissingKwh: worstMissing,
    missedEnergyKwh: missedEnergy,
    totalRequestedKwh: totalRequested,
    deliveredPct,
    peakKw: peak,
    energyKwh,
    powerKw,
    trace,
    segments,
    background,
  };
}

/** Replay with every car charging at full power and no cable limit. */
export function plugAndCharge(garage, options = {}) {
  return replay(garage, 1, 'plug', options);
}

/** Highest total power if every car charges at full power on arrival. */
export function plugAndChargePeak(garage, options = {}) {
  return plugAndCharge(garage, { ...options, detail: false }).peakKw;
}

function fillSteps(raw, duration) {
  const steps = [];
  let cursor = 0;
  for (const [start, end, value] of raw) {
    if (end <= cursor || start >= duration) continue;
    const a = Math.max(start, cursor);
    const b = Math.min(end, duration);
    if (b <= a) continue;
    if (a > cursor + 1e-6) pushInterval(steps, cursor, a, 0);
    pushInterval(steps, a, b, value);
    cursor = b;
  }
  if (cursor < duration - 1e-6) {
    pushInterval(steps, cursor, duration, 0);
  } else if (steps.length > 0) {
    steps[steps.length - 1][1] = duration;
  } else {
    steps.push([0, duration, 0]);
  }
  return steps;
}

function clippedTraceSteps(trace, weekStart, weekEnd) {
  const raw = [];
  for (const [start, end, value] of trace) {
    if (end <= weekStart) continue;
    if (start >= weekEnd) break;
    const a = Math.max(start, weekStart) - weekStart;
    const b = Math.min(end, weekEnd) - weekStart;
    if (b > a && value > 0) raw.push([a, b, value]);
  }
  return fillSteps(raw, WEEK_SECONDS);
}

function plugWeekSteps(garage, energyKwh, powerKw, weekStart, weekEnd) {
  const events = [];
  for (let i = 0; i < garage.count; i += 1) {
    const energy = energyKwh[i];
    const power = powerKw[i];
    if (energy <= 0 || power <= 0) continue;
    const start = garage.arriveSec[i];
    const end = Math.min(garage.leaveSec[i], start + (energy / power) * 3600);
    if (end <= weekStart || start >= weekEnd) continue;
    const a = Math.max(start, weekStart) - weekStart;
    const b = Math.min(end, weekEnd) - weekStart;
    if (b <= a) continue;
    events.push([a, power]);
    events.push([b, -power]);
  }
  events.sort((a, b) => a[0] - b[0]);
  const raw = [];
  let index = 0;
  let current = 0;
  let previous = 0;
  while (index < events.length) {
    const time = events[index][0];
    if (time > previous && current > 0) raw.push([previous, time, current]);
    while (index < events.length && events[index][0] === time) {
      current += events[index][1];
      index += 1;
    }
    previous = time;
  }
  if (previous < WEEK_SECONDS && current > 0) {
    raw.push([previous, WEEK_SECONDS, current]);
  }
  return fillSteps(raw, WEEK_SECONDS);
}

function backgroundWeekSteps(background, weekStart, weekEnd) {
  const raw = [];
  const values = background.demandKw;
  const firstIndex = Math.max(
    0,
    Math.floor((weekStart - background.startSec) / HALF_HOUR_SECONDS) - 1,
  );
  for (let i = firstIndex; i < values.length; i += 1) {
    const start = background.startSec + i * HALF_HOUR_SECONDS;
    const end = start + HALF_HOUR_SECONDS;
    if (end <= weekStart) continue;
    if (start >= weekEnd) break;
    const value = values[i];
    if (value <= 0) continue;
    const a = Math.max(start, weekStart) - weekStart;
    const b = Math.min(end, weekEnd) - weekStart;
    if (b > a) raw.push([a, b, value]);
  }
  return fillSteps(raw, WEEK_SECONDS);
}

function appendScalarStep(out, start, end, value) {
  if (end <= start + 1e-9) return;
  const last = out[out.length - 1];
  if (
    last &&
    Math.abs(last[2] - value) <= 1e-10 &&
    Math.abs(last[1] - start) <= 1e-4
  ) {
    last[1] = end;
    return;
  }
  out.push([start, end, value]);
}

function appendStackStep(out, start, end, homes, cars) {
  if (end <= start + 1e-9) return;
  const last = out[out.length - 1];
  if (
    last &&
    Math.abs(last[2] - homes) <= 1e-10 &&
    Math.abs(last[3] - cars) <= 1e-10 &&
    Math.abs(last[1] - start) <= 1e-4
  ) {
    last[1] = end;
    return;
  }
  out.push([start, end, homes, cars]);
}

function combineWeekSteps(a, b, append) {
  const points = [];
  for (const step of a) points.push(step[0], step[1]);
  for (const step of b) points.push(step[0], step[1]);
  points.sort((x, y) => x - y);
  const unique = [];
  for (const point of points) {
    const value = Math.max(0, Math.min(WEEK_SECONDS, point));
    if (
      unique.length === 0 ||
      value - unique[unique.length - 1] > 1e-6
    ) {
      unique.push(value);
    }
  }
  if (unique.length === 0 || unique[0] > 1e-6) unique.unshift(0);
  if (unique[unique.length - 1] < WEEK_SECONDS - 1e-6) {
    unique.push(WEEK_SECONDS);
  } else {
    unique[unique.length - 1] = WEEK_SECONDS;
  }
  const out = [];
  let ia = 0;
  let ib = 0;
  for (let k = 0; k < unique.length - 1; k += 1) {
    const start = unique[k];
    const end = unique[k + 1];
    if (end <= start + 1e-9) continue;
    const middle = 0.5 * (start + end);
    while (ia < a.length - 1 && a[ia][1] <= middle) ia += 1;
    while (ib < b.length - 1 && b[ib][1] <= middle) ib += 1;
    const av =
      a[ia] && start >= a[ia][0] - 1e-6 && start < a[ia][1] + 1e-6
        ? a[ia][2]
        : 0;
    const bv =
      b[ib] && start >= b[ib][0] - 1e-6 && start < b[ib][1] + 1e-6
        ? b[ib][2]
        : 0;
    append(out, start, end, av, bv);
  }
  return out;
}

function addStepSeries(a, b) {
  return combineWeekSteps(a, b, (out, start, end, av, bv) =>
    appendScalarStep(out, start, end, av + bv),
  );
}

function stackStepSeries(homes, cars) {
  return combineWeekSteps(homes, cars, (out, start, end, h, c) =>
    appendStackStep(out, start, end, h, c),
  );
}

/** Return the energy received by a week session at an offset in seconds. */
export function receivedAtOffsetKwh(session, offsetSec) {
  let total = session.receivedBeforeKwh;
  for (const [start, end, power] of session.segments) {
    if (offsetSec <= start) break;
    const clipped = Math.min(end, offsetSec);
    if (clipped > start) total += (power * (clipped - start)) / 3600;
  }
  if (total < 0) total = 0;
  if (total > session.energyKwh) total = session.energyKwh;
  return total;
}

/**
 * Extract one Monday-to-Sunday week from a detailed replay.
 *
 * The week has the total garage power as steps, the everyone-at-once power
 * as comparison steps, and every session that overlaps the week with its
 * clipped charge segments. All offsets are seconds from Monday 00:00.
 */
export function buildWeek(garage, result, weekIndex, options = {}) {
  if (!result.segments) {
    throw new Error('week view needs a replay with detail enabled');
  }
  let background = null;
  if (options && typeof options === 'object') {
    if (Object.prototype.hasOwnProperty.call(options, 'background')) {
      background = options.background;
    } else if (options.demandKw) {
      background = options;
    }
  }
  if (!background && result.background) background = result.background;
  const weekStart = weekIndex * WEEK_SECONDS;
  const weekEnd = weekStart + WEEK_SECONDS;
  const energyKwh = result.energyKwh;
  const powerKw = result.powerKw;
  const sessions = [];
  const cars = Array.from({ length: garage.cars }, (_, index) => ({
    car: index + 1,
    sessions: [],
  }));
  for (let i = 0; i < garage.count; i += 1) {
    const arrive = garage.arriveSec[i];
    const leave = garage.leaveSec[i];
    if (arrive >= weekEnd || leave <= weekStart) continue;
    const source = result.segments[i] || [];
    let receivedBeforeKwh = 0;
    const clipped = [];
    for (const [start, end, power] of source) {
      if (start < weekStart) {
        const clippedEnd = Math.min(end, weekStart);
        if (clippedEnd > start) {
          receivedBeforeKwh += (power * (clippedEnd - start)) / 3600;
        }
      }
      if (end <= weekStart || start >= weekEnd) continue;
      const a = Math.max(start, weekStart) - weekStart;
      const b = Math.min(end, weekEnd) - weekStart;
      if (b > a) clipped.push([a, b, power]);
    }
    const clipStart = Math.max(arrive, weekStart) - weekStart;
    const clipEnd = Math.min(leave, weekEnd) - weekStart;
    const energy = energyKwh[i];
    let receivedAtEnd = Math.min(energy, receivedBeforeKwh);
    const chargePoints = [[clipStart, receivedAtEnd]];
    for (const [start, end, power] of clipped) {
      if (start > chargePoints[chargePoints.length - 1][0]) {
        chargePoints.push([start, receivedAtEnd]);
      }
      receivedAtEnd = Math.min(energy, receivedAtEnd + (power * (end - start)) / 3600);
      chargePoints.push([end, receivedAtEnd]);
    }
    if (clipEnd > chargePoints[chargePoints.length - 1][0]) {
      chargePoints.push([clipEnd, receivedAtEnd]);
    }
    const session = {
      index: i,
      car: garage.car[i],
      arriveSec: arrive,
      leaveSec: leave,
      energyKwh: energy,
      powerKw: powerKw[i],
      deliveredKwh: result.deliveredKwh[i],
      missingKwh: result.missingKwh[i],
      short: result.short[i] === 1,
      clipStart,
      clipEnd,
      receivedBeforeKwh,
      receivedAtEndKwh: receivedAtEnd,
      chargePoints,
      segments: clipped,
    };
    sessions.push(session);
    cars[session.car - 1].sessions.push(session);
  }
  sessions.sort(
    (a, b) => a.car - b.car || a.clipStart - b.clipStart || a.index - b.index,
  );
  for (const car of cars) {
    car.sessions.sort(
      (a, b) => a.clipStart - b.clipStart || a.index - b.index,
    );
  }
  const steps = clippedTraceSteps(result.trace, weekStart, weekEnd);
  let plugSteps = plugWeekSteps(
    garage,
    energyKwh,
    powerKw,
    weekStart,
    weekEnd,
  );
  let homeSteps = null;
  let stackSteps = null;
  let totalSteps = null;
  let homePeakKw = null;
  let totalPeakKw = null;
  if (background) {
    homeSteps = backgroundWeekSteps(background, weekStart, weekEnd);
    plugSteps = addStepSeries(plugSteps, homeSteps);
    stackSteps = stackStepSeries(homeSteps, steps);
    totalSteps = stackSteps.map(([start, end, homes, cars]) => [
      start,
      end,
      homes + cars,
    ]);
    homePeakKw = 0;
    for (const [, , value] of homeSteps) {
      if (value > homePeakKw) homePeakKw = value;
    }
    totalPeakKw = 0;
    for (const [, , value] of totalSteps) {
      if (value > totalPeakKw) totalPeakKw = value;
    }
  }
  let peakKw = 0;
  for (const [, , value] of steps) if (value > peakKw) peakKw = value;
  let plugPeakKw = 0;
  for (const [, , value] of plugSteps) if (value > plugPeakKw) plugPeakKw = value;
  return {
    weekIndex,
    startSec: weekStart,
    endSec: weekEnd,
    steps,
    plugSteps,
    homeSteps,
    stackSteps,
    totalSteps,
    peakKw,
    plugPeakKw,
    homePeakKw,
    totalPeakKw,
    sessions,
    cars,
  };
}

/** Return the weeks with total requested energy, median week and hardest week. */
export function findWeeks(garage) {
  let maxWeek = 0;
  for (let i = 0; i < garage.count; i += 1) {
    const week = Math.floor(garage.arriveSec[i] / WEEK_SECONDS);
    if (week > maxWeek) maxWeek = week;
  }
  const energyKwh = new Float64Array(maxWeek + 1);
  for (let i = 0; i < garage.count; i += 1) {
    const week = Math.floor(garage.arriveSec[i] / WEEK_SECONDS);
    if (week >= 0) energyKwh[week] += garage.energyKwh[i];
  }
  const sorted = Array.from(energyKwh).sort((a, b) => a - b);
  const median = sorted[Math.floor(sorted.length / 2)];
  let normalWeek = 0;
  for (let week = 0; week < energyKwh.length; week += 1) {
    if (Math.abs(energyKwh[week] - median) < 1e-9) {
      normalWeek = week;
      break;
    }
  }
  let hardestWeek = 0;
  for (let week = 1; week < energyKwh.length; week += 1) {
    if (energyKwh[week] > energyKwh[hardestWeek]) hardestWeek = week;
  }
  return {
    count: maxWeek + 1,
    energyKwh,
    hardestWeek,
    normalWeek,
  };
}

/** Copy the scalar outcome of a replay for the page and the worker. */
export function summarizeReplay(result) {
  return {
    rule: result.rule,
    connectionKw: result.connectionKw,
    sessionCount: result.sessionCount,
    shortCount: result.shortCount,
    worstMissingKwh: result.worstMissingKwh,
    totalRequestedKwh: result.totalRequestedKwh,
    deliveredPct: result.deliveredPct,
    peakKw: result.peakKw,
  };
}

/** Smallest whole-number connection with no short session. */
export function minimumWholeCableKw(garage, rule = 'leaving', options = {}) {
  if (rule === 'plug') throw new Error('the plug rule ignores the cable size');
  const summaryOptions = { ...options, detail: false };
  const background = options.background || null;
  const valid = (kW) =>
    replay(garage, kW, rule, summaryOptions).shortCount === 0;
  const defaultLow = background
    ? Math.ceil(background.peakKw - 1e-9)
    : 8;
  const defaultHigh = background ? 120 : 70;
  let low = Math.ceil(Number(options.minKw ?? defaultLow));
  let high = Math.ceil(Number(options.maxKw ?? defaultHigh));
  if (!Number.isFinite(low) || !Number.isFinite(high) || low < 1 || high < low) {
    throw new Error('invalid cable size range');
  }
  if (!valid(high)) {
    throw new Error('no tested cable size serves every session');
  }
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (valid(middle)) high = middle;
    else low = middle + 1;
  }
  return low;
}
