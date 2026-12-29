// Background worker: keeps the page responsive while replaying 14 months.

import {
  buildWeek,
  minimumWholeCableKw,
  parseBuilding,
  parseGarage,
  replay,
  summarizeReplay,
} from './model.mjs';

let garage = null;
let building = null;
let lastResult = null;
const leavingMin = { cars: null, building: null };

self.onmessage = (event) => {
  const message = event.data;
  try {
    if (message.type === 'init') {
      garage = parseGarage(message.data);
      return;
    }
    if (message.type === 'building') {
      building = parseBuilding(message.data);
      return;
    }
    if (!garage) throw new Error('garage data is not loaded yet');
    if (message.type === 'replay') {
      const mode = message.mode === 'building' ? 'building' : 'cars';
      const background = mode === 'building' ? building : null;
      if (mode === 'building' && !background) {
        throw new Error('building data is not loaded yet');
      }
      const options = { ...(message.options || {}), background };
      const result = replay(garage, message.size, message.rule, options);
      lastResult = result;
      if (message.needLeavingMin && leavingMin[mode] === null) {
        leavingMin[mode] = minimumWholeCableKw(
          garage,
          'leaving',
          background ? { background } : {},
        );
      }
      const week = buildWeek(garage, result, message.weekIndex, { background });
      self.postMessage({
        type: 'replay',
        id: message.id,
        mode,
        summary: summarizeReplay(result),
        week,
        leavingMin: leavingMin[mode],
      });
      return;
    }
    if (message.type === 'week') {
      if (!lastResult) throw new Error('no replay is ready yet');
      const week = buildWeek(garage, lastResult, message.weekIndex, {
        background: lastResult.background || null,
      });
      self.postMessage({ type: 'week', id: message.id, week });
      return;
    }
  } catch (error) {
    self.postMessage({
      type: 'error',
      id: message && message.id,
      message: error instanceof Error ? error.message : String(error),
    });
  }
};
