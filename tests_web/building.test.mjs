import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  buildWeek,
  minimumWholeCableKw,
  parseBuilding,
  parseGarage,
  replay,
} from '../web/js/model.mjs';

const garageData = JSON.parse(
  readFileSync(new URL('../web/garage.json', import.meta.url), 'utf8'),
);
const buildingText = readFileSync(
  new URL('../web/building.json', import.meta.url),
  'utf8',
);
const buildingData = JSON.parse(buildingText);
const fixture = JSON.parse(
  readFileSync(new URL('./building_fixture.json', import.meta.url), 'utf8'),
);
const garage = parseGarage(garageData);
const building = parseBuilding(buildingData);

test('building data is compact, complete and credited', () => {
  assert.ok(Buffer.byteLength(buildingText) < 130 * 1024);
  assert.ok(Buffer.byteLength(buildingText) < 130_000);
  assert.equal(buildingData.first_half_hour, 0);
  assert.equal(buildingData.demand.length, 21744);
  assert.equal(building.count, 21744);
  assert.ok(Math.abs(building.peakKw - fixture.own_peak_kw) < 1e-9);
  assert.ok(Math.abs(building.peakKw - 50.75) < 1e-9);
  assert.equal(building.demandAt(0), buildingData.demand[0] / 100);
  assert.match(buildingData.credit, /Low Carbon London smart meter data/);
  assert.match(buildingData.credit, /S\. Tindemans/);
  assert.match(buildingData.license, /CC BY 4\.0/);
});

test('short sessions with the building match Python at 1.0 and 1.1 times own peak', () => {
  for (const multiplier of ['1.0', '1.1']) {
    const expected = fixture.multiples[multiplier];
    const connection = building.peakKw * Number(multiplier);
    assert.ok(Math.abs(connection - expected.connection_kw) < 1e-9);
    for (const rule of ['share', 'first', 'leaving']) {
      const result = replay(garage, connection, rule, {
        detail: false,
        background: building,
      });
      assert.equal(
        result.shortCount,
        expected.rules[rule].short_count,
        `${rule} at ${multiplier} times own peak`,
      );
      assert.ok(
        Math.abs(result.missedEnergyKwh - expected.rules[rule].missed_energy_kwh) <
          0.001,
        `${rule} missed energy at ${multiplier}`,
      );
    }
  }
});

test('missing energy per session with the building matches Python at 50.8 kW', () => {
  const expected = fixture.at_50_8_share;
  assert.equal(expected.missing_kwh.length, garage.count);
  const result = replay(garage, expected.connection_kw, 'share', {
    background: building,
  });
  assert.equal(result.shortCount, expected.short_count);
  let worst = 0;
  for (let i = 0; i < garage.count; i += 1) {
    const difference = Math.abs(result.missingKwh[i] - expected.missing_kwh[i]);
    if (difference > worst) worst = difference;
    assert.ok(
      difference < 0.001,
      `session ${i}: JavaScript ${result.missingKwh[i]} vs Python ${expected.missing_kwh[i]}`,
    );
  }
  assert.ok(worst < 0.001);
});

test('homes plus cars never exceed the connection unless homes alone do', () => {
  const sizes = [40, building.peakKw, building.peakKw * 1.1, 58];
  for (const rule of ['share', 'first', 'leaving']) {
    for (const size of sizes) {
      const result = replay(garage, size, rule, {
        background: building,
      });
      if (size >= building.peakKw) assert.ok(result.trace.length > 0);
      for (const [start, end, power] of result.trace) {
        assert.ok(end > start);
        const homes = building.demandAt(start);
        if (homes <= size + 1e-9) {
          assert.ok(
            homes + power <= size + 1e-9,
            `${rule} at ${size} kW: ${homes} + ${power} kW`,
          );
        }
      }
    }
  }
});

test('building view has homes, stacked cars and a homes-plus-plug outline', () => {
  const result = replay(garage, 58, 'leaving', { background: building });
  const week = buildWeek(garage, result, 9);
  assert.ok(week.homeSteps && week.homeSteps.length > 0);
  assert.ok(week.stackSteps && week.stackSteps.length > 0);
  assert.ok(week.totalSteps && week.totalSteps.length > 0);
  assert.ok(week.homePeakKw > 0);
  assert.ok(week.totalPeakKw >= week.homePeakKw);
  assert.ok(week.plugPeakKw > week.homePeakKw);
  assert.ok(week.peakKw <= 58 + 1e-9);
  for (const [start, end, homes, cars] of week.stackSteps) {
    assert.ok(end > start);
    assert.ok(homes >= 0);
    assert.ok(cars >= 0);
  }
  let stackTop = 0;
  for (const [, , value] of week.totalSteps) {
    if (value > stackTop) stackTop = value;
  }
  assert.ok(stackTop <= 58 + 1e-9);
});

test('building leaving-first smallest whole connection is 58 kW and fast', () => {
  const started = performance.now();
  const result = replay(garage, 58, 'leaving', {
    detail: false,
    background: building,
  });
  const elapsed = performance.now() - started;
  assert.equal(result.shortCount, 0);
  assert.ok(elapsed < 500, `full record took ${elapsed.toFixed(1)} ms`);
  assert.ok(
    replay(garage, 57, 'leaving', { detail: false, background: building })
      .shortCount > 0,
  );
  assert.equal(minimumWholeCableKw(garage, 'leaving', { background: building }), 58);
});
