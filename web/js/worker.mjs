// Background worker: keeps the page responsive while replaying 14 months.

import {
  buildWeek,
  minimumWholeCableKw,
  parseGarage,
  replay,
  summarizeReplay,
} from './model.mjs';

let garage = null;
let lastResult = null;
let leavingMin = null;

self.onmessage = (event) => {
  const message = event.data;
  try {
    if (message.type === 'init') {
      garage = parseGarage(message.data);
      return;
    }
    if (!garage) throw new Error('garage data is not loaded yet');
    if (message.type === 'replay') {
      const result = replay(garage, message.size, message.rule, message.options);
      lastResult = result;
      if (message.needLeavingMin && leavingMin === null) {
        leavingMin = minimumWholeCableKw(garage, 'leaving', {});
      }
      const week = buildWeek(garage, result, message.weekIndex);
      self.postMessage({
        type: 'replay',
        id: message.id,
        summary: summarizeReplay(result),
        week,
        leavingMin,
      });
      return;
    }
    if (message.type === 'week') {
      if (!lastResult) throw new Error('no replay is ready yet');
      const week = buildWeek(garage, lastResult, message.weekIndex);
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
