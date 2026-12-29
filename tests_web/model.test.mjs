import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  buildWeek,
  findWeeks,
  minimumWholeCableKw,
  parseGarage,
  plugAndChargePeak,
  replay,
} from '../web/js/model.mjs';

const garageData = JSON.parse(
  readFileSync(new URL('../web/garage.json', import.meta.url), 'utf8'),
);
const fixture = JSON.parse(
  readFileSync(new URL('./fixture.json', import.meta.url), 'utf8'),
);
const study = JSON.parse(
  readFileSync(new URL('../results/study.json', import.meta.url), 'utf8'),
);
const garage = parseGarage(garageData);
const SIZES = [12, 16, 20, 24, 28, 32, 40];

test('short session counts match the Python study for all rules and sizes', () => {
  assert.equal(garage.count, 6371);
  for (const rule of ['share', 'first', 'leaving']) {
    const expected =
      study.connection_sizes.ASK.rules[rule].without_six_amp.short_sessions;
    for (let i = 0; i < SIZES.length; i += 1) {
      const result = replay(garage, SIZES[i], rule, { detail: false });
      assert.equal(
        result.shortCount,
        expected[i],
        `${rule} at ${SIZES[i]} kW`,
      );
    }
  }
});

test('plug-and-charge peak is 63.7 kW', () => {
  const peak = plugAndChargePeak(garage);
  assert.ok(Math.abs(peak - 63.7) < 0.05, `peak is ${peak}`);
  assert.ok(Math.abs(peak - 63.7015) < 0.001, `peak is ${peak}`);
  const result = replay(garage, 24, 'plug', { detail: false });
  assert.equal(result.shortCount, 0);
  assert.ok(Math.abs(result.peakKw - peak) < 1e-9);
});

test('missing energy per session matches the Python fixture within 0.001 kWh', () => {
  assert.equal(fixture.missing_kwh.length, garage.count);
  const result = replay(garage, fixture.connection_kw, fixture.rule);
  assert.equal(result.shortCount, fixture.short_count);
  let worst = 0;
  for (let i = 0; i < garage.count; i += 1) {
    const difference = Math.abs(result.missingKwh[i] - fixture.missing_kwh[i]);
    if (difference > worst) worst = difference;
    assert.ok(
      difference < 0.001,
      `session ${i}: JavaScript ${result.missingKwh[i]} vs Python ${fixture.missing_kwh[i]}`,
    );
  }
  assert.ok(worst < 0.001);
});

test('total garage power never exceeds the cable size', () => {
  for (const rule of ['share', 'first', 'leaving']) {
    for (const size of [12, 20, 24, 40]) {
      const result = replay(garage, size, rule);
      assert.ok(
        result.peakKw <= size + 1e-9,
        `${rule} peak ${result.peakKw} above ${size} kW`,
      );
      for (const [start, end, value] of result.trace) {
        assert.ok(end > start);
        assert.ok(
          value <= size + 1e-9,
          `${rule} trace ${value} kW above ${size} kW`,
        );
      }
      for (const segments of result.segments) {
        for (const [, , value] of segments) {
          assert.ok(
            value <= size + 1e-9,
            `${rule} session draw ${value} kW above ${size} kW`,
          );
        }
      }
    }
  }
});

test('the week view and leaving-first minimum come from the model', () => {
  const weeks = findWeeks(garage);
  assert.equal(weeks.count, 65);
  assert.equal(weeks.hardestWeek, 9);
  assert.equal(weeks.normalWeek, 20);
  const result = replay(garage, 24, 'share');
  const week = buildWeek(garage, result, weeks.hardestWeek);
  assert.equal(week.cars.length, 21);
  assert.ok(week.sessions.length > 0);
  assert.ok(Math.abs(week.plugPeakKw - 61.14) < 0.5);
  assert.ok(week.peakKw <= 24 + 1e-9);
  assert.equal(minimumWholeCableKw(garage, 'leaving'), 21);
});
