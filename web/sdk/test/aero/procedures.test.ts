import { describe, expect, it, vi } from 'vitest';
import type { Api } from '../../src/api.ts';
import { Aero } from '../../src/aero/aero.ts';
import { flatMap, LabelBoard } from '../../src/aero/board.ts';
import { Finger } from '../../src/aero/finger.ts';
import { DEFAULT_PROCEDURE_KINDS } from '../../src/aero/kinds.ts';
import type { AeroScene } from '../../src/aero/parts.ts';
import { chosenLegs, chosenProcedures } from '../../src/aero/procedureChoice.ts';
import {
  fixesOf,
  heightLabel,
  mergedPlaces,
  procedureNames,
  selectedLabels,
} from '../../src/aero/procedureLabels.ts';
import { holdColor } from '../../src/aero/procedureSet.ts';
import { Region } from '../../src/aero/region.ts';
import type { AeroSetInfo, AeroView } from '../../src/aero/types.ts';
import {
  COLOR_SHIFT,
  WAY_ARROWS,
  WAY_DASHED,
  WAY_DOTTED,
  WAY_EDGE,
  WAY_MIDDLE_ARROW,
  type Ways,
} from '../../src/aero/ways.ts';
import { initialState } from '../../src/state.ts';
import { createStore } from '../../src/store.ts';
import type { ViewerState } from '../../src/types.ts';
import { packedColor } from '../../src/style/color.ts';
import { builtIn } from '../style/table.ts';
import {
  airspaceBytes,
  procedureBytes,
  type ProcedureRow,
  procedures,
  procedureSet,
  setInfo,
  tableBytes,
} from './sets.ts';

/** There is no canvas here to draw them on. */
vi.mock('../../src/aero/symbols.ts', async (original) => ({
  ...(await original<object>()),
  symbolSheet: () => ({}),
}));

const style = builtIn.dark;
const SET = 'test/XX/2026-01-01';
const camera = (zoom = 9, more = {}) => ({
  ...{ longitude: 10, latitude: 50, zoom, pitch: 0, bearing: 0, ...more },
});

/** From two runways to a common fix, and on to the north. */
const departure: ProcedureRow = {
  ...{ uid: 'dep', name: 'NORTH 1A', designator: 'NORTH1A', runways: '09/27' },
  legs: [
    {
      ...{ part: 0, part_runways: '09', type: 'CA', height_rule: 'at_or_above', lower_text: '1000 ft MSL' },
      path: [
        [10, 50, 100],
        [10.1, 50, 400],
      ],
    },
    {
      ...{ part: 0, part_runways: '09', type: 'DF', end_fix: 'COMMON' },
      path: [
        [10.1, 50, 400],
        [10, 50.2, 1000],
      ],
    },
    {
      ...{ part: 1, part_runways: '27', type: 'DF', end_fix: 'COMMON' },
      path: [
        [9.95, 50, 100],
        [10, 50.2, 1000],
      ],
    },
    {
      ...{ part: 2, type: 'TF', start_fix: 'COMMON', end_fix: 'NORTH', speed_text: 'max 220 kt' },
      ...{ height_rule: 'at', lower_text: 'FL 100', upper_text: 'FL 100' },
      path: [
        [10, 50.2, 1000],
        [10, 50.6, 3000],
      ],
    },
  ],
};
/** Has the last leg of the other one, and none for a runway. */
const twin: ProcedureRow = {
  ...{ uid: 'twin', name: 'NORTH 10B', legs: [{ ...departure.legs[3]!, part: 0 }] },
};
const route: ProcedureRow = {
  ...{ uid: 'route', name: 'ECHO', kind: 'vfr_route', airport: null },
  legs: [
    {
      path: [
        [10.3, 50],
        [10.5, 50],
      ],
    },
  ],
};
const words: ProcedureRow = { uid: 'words', name: 'OLD 2C', airport: 'XXBB', runways: '18', legs: [] };
const approach: ProcedureRow = {
  ...{ uid: 'app', name: 'ILS RWY 09', kind: 'approach', runways: '09' },
  legs: [
    { type: 'IF', end_fix: 'START', at: [9.5, 50], lower_text: '4000 ft MSL' },
    {
      ...{ type: 'TF', start_fix: 'START', end_fix: 'RW09' },
      path: [
        [9.5, 50],
        [9.95, 50],
      ],
    },
  ],
};
/** Two ways to a corner at 10° east, where only the first one turns before it. The turn after it is for both. */
const turning: ProcedureRow = {
  ...{ uid: 'turning', name: 'EAST 1A', runways: '09/27' },
  legs: [
    {
      ...{ part: 0, part_runways: '09', end_fix: 'CORNER', fly_over: false, turn_speed_text: '210 kt' },
      path: [
        [9.8, 50, 100],
        [10, 50, 1100],
      ],
      lines: [
        {
          kind: 'solid',
          path: [
            [9.8, 50, 100],
            [9.95, 50, 850],
          ],
        },
        {
          kind: 'corner',
          path: [
            [9.95, 50, 850],
            [10, 50, 1100],
          ],
        },
      ],
      turns: [
        {
          next: 2,
          path: [
            [9.95, 50, 850],
            [9.985, 50.01, 1000],
            [10, 50.03, 1200],
          ],
        },
      ],
    },
    {
      ...{ part: 1, part_runways: '27', end_fix: 'CORNER', fly_over: true },
      path: [
        [10.2, 50, 100],
        [10, 50, 1100],
      ],
    },
    {
      ...{ part: 2, start_fix: 'CORNER', end_fix: 'LAST' },
      path: [
        [10, 50, 1100],
        [10, 50.3, 2000],
      ],
      lines: [
        {
          kind: 'corner',
          path: [
            [10, 50, 1100],
            [10, 50.03, 1200],
          ],
        },
        {
          kind: 'solid',
          path: [
            [10, 50.03, 1200],
            [10, 50.3, 2000],
          ],
        },
      ],
    },
  ],
};
const ALL = [departure, twin, route, words, approach];

const EVERYTHING = { kinds: null, airports: null, runways: null };
const flags = (rows: ProcedureRow[], choice: Partial<Parameters<typeof chosenProcedures>[1]>) =>
  rows
    .filter((_, i) => chosenProcedures(procedures(rows), { ...EVERYTHING, ...choice })[i])
    .map(({ uid }) => uid);

describe('the table of procedures', () => {
  it('gives a procedure with its parts and legs', () => {
    const table = procedures(ALL);
    const whole = table.wholeProcedure(0);
    expect(whole).toMatchObject({
      ...{ ref: { set: SET, uid: 'dep', name: 'NORTH 1A' }, kind: 'sid', airport: 'XXAA' },
      ...{ runways: ['09', '27'], rnav: true, hasPath: true },
    });
    expect(whole.parts.map(({ runways, legs }) => [runways, legs.length])).toEqual([
      ...[
        [['09'], 2],
        [['27'], 1],
        [[], 1],
      ],
    ]);
    expect(whole.parts[2]!.legs[0]).toMatchObject({
      ...{ type: 'TF', start: 'COMMON', end: 'NORTH', height: 'FL 100', heightRule: 'at', course: null },
      ...{ speed: 'max 220 kt', flyOver: null, hasPath: true },
    });
    expect(table.procedure(0).parts).toEqual([]);
    expect(table.wholeProcedure(3)).toMatchObject({ hasPath: false, parts: [] });
    expect(table.wholeProcedure(4).parts[0]!.legs.map(({ hasPath }) => hasPath)).toEqual([false, true]);
  });

  it('finds one again by its name if the ids are new', () => {
    const table = procedures([departure, { ...twin, name: 'TWO' }, { ...route, name: 'TWO' }]);
    expect(table.indexOf({ uid: 'route', name: '' })).toBe(2);
    expect(table.indexOf({ uid: 'gone', name: 'NORTH 1A' })).toBe(0);
    expect(table.indexOf({ uid: 'gone', name: 'TWO' })).toBe(-1);
  });

  it('knows the box, also across the 180th meridian and without a path', () => {
    const across: ProcedureRow = {
      uid: 'x',
      legs: [
        {
          path: [
            [179, 1],
            [180, 1.5],
            [-180, 1.5],
            [-179, 2],
          ],
          path_starts: [0, 2],
        },
      ],
    };
    const fixes: ProcedureRow = { uid: 'y', legs: [{ at: [1, 2] }, { at: [3, 4] }, {}] };
    const table = procedures([departure, across, fixes, words]);
    expect(table.box(0)).toEqual([9.95, 50, 10.1, 50.6]);
    expect(table.box(1)).toEqual([179, 1, -179, 2]);
    expect(table.box(2)).toEqual([1, 2, 3, 4]);
    expect(table.box(3)).toBeNull();
  });

  it('may be empty', () => {
    const set = procedureSet([]);
    set.choose(EVERYTHING);
    expect(set.shownCount).toBe(0);
  });
});

describe('the choice', () => {
  it('is by kind, airport and runway', () => {
    expect(flags(ALL, {})).toHaveLength(5);
    expect(flags(ALL, { kinds: DEFAULT_PROCEDURE_KINDS })).toEqual(['dep', 'twin', 'route', 'words']);
    // What belongs to no airport stays.
    expect(flags(ALL, { airports: ['XXBB'] })).toEqual(['route', 'words']);
    expect(flags(ALL, { airports: [] })).toEqual(['route']);
  });

  it('of a runway limits only its own airport, and nothing that names no runway', () => {
    expect(flags(ALL, { runways: ['XXAA/27'] })).toEqual(['dep', 'twin', 'route', 'words']);
    expect(flags(ALL, { runways: ['XXBB/36'] })).toEqual(['dep', 'twin', 'route', 'app']);
  });

  it('of a runway without a line does not draw that of another one', () => {
    const half: ProcedureRow = {
      ...{ uid: 'half', runways: '09/27' },
      legs: [
        { ...departure.legs[0]!, part: 0, part_runways: '09' },
        { part: 1, part_runways: '27', end_fix: 'COMMON', at: [10, 50.2] },
      ],
    };
    const set = procedureSet([half]);
    set.choose({ ...EVERYTHING, runways: ['XXAA/27'] });
    expect([set.shownCount, set.shown('sid')]).toEqual([0, []]);
    set.choose({ ...EVERYTHING, runways: ['XXAA/09'] });
    expect([set.shownCount, set.shown('sid')]).toEqual([1, [0]]);
    set.choose({ ...EVERYTHING, runways: ['XXAA/27'] });
    // Selected in the list, it shows what there is.
    expect(set.drawnLegsOf(0)).toEqual([0]);
  });

  it('leaves out the parts for other runways', () => {
    const table = procedures(ALL);
    expect(chosenLegs(table, 0)).toEqual([0, 1, 2, 3]);
    expect(chosenLegs(table, 0, ['XXAA/27'])).toEqual([2, 3]);
    expect(chosenLegs(table, 0, ['XXBB/18'])).toEqual([0, 1, 2, 3]);
  });
});

describe('the lines', () => {
  const { paths } = procedureSet(ALL);
  const mark = (0xabcdef << COLOR_SHIFT) >>> 0;

  it('are drawn once where procedures share a leg', () => {
    expect(Array.from(paths.sameAs.subarray(0, 5))).toEqual([0, 1, 2, 3, 3]);
    const edges = (legs: number[]) => paths.ways(legs, () => mark).marks.filter((value) => value).length;
    expect(edges([3])).toBe(1);
    expect(edges([3, 4])).toBe(1);
    // In two colours they are two lines.
    expect(paths.ways([3, 4], (leg) => (leg === 3 ? 0 : 256)).marks.filter((value) => value)).toHaveLength(2);
  });

  it('meet the next leg of their part without a gap', () => {
    const { corners, marks, heights, distances } = paths.ways([0], () => mark);
    expect(Array.from(marks)).toEqual([0, mark + WAY_EDGE, 0, 0]);
    // Before its beginning is nothing, after its end the second corner of the next leg.
    expect(Array.from(corners.subarray(0, 2))).toEqual(Array.from(corners.subarray(2, 4)));
    const next = paths.ways([1], () => mark);
    expect(Array.from(corners.subarray(6, 8))).toEqual(Array.from(next.corners.subarray(4, 6)));
    expect(Array.from(next.corners.subarray(0, 2))).toEqual(Array.from(corners.subarray(2, 4)));
    expect(Array.from(heights)).toEqual([100, 100, 400, 1000]);
    // Dashes and arrows go on where the last leg ends.
    expect(next.distances[1]).toBe(distances[2]);
  });

  it('do not go around the world where they are cut', () => {
    const { paths: across } = procedureSet([
      {
        uid: 'x',
        legs: [
          {
            path: [
              [179, 0],
              [180, 0],
              [-180, 0],
              [-179, 0],
            ],
            path_starts: [0, 2],
          },
        ],
      },
    ]);
    expect(across.ways([0, 1], () => mark).marks.filter((value) => value)).toHaveLength(2);
    expect(across.lengthOf(0) + across.lengthOf(1)).toBeCloseTo((2 * 512) / 360, 5);
  });

  it('have places at each part of their length', () => {
    expect(paths.placeOn(3, 0)).toEqual([10, expect.closeTo(50.2), 1000]);
    expect(paths.placeOn(3, 1)).toEqual([10, expect.closeTo(50.6), 3000]);
    expect(paths.placeOn(3, 0.5)[2]).toBeCloseTo(2000);
  });

  it('lie on the ground if no height is known', () => {
    const { heights } = paths.ways([5], () => mark);
    expect(Array.from(heights)).toEqual([0, 0, 0, 0]);
  });
});

describe('estimated turns', () => {
  const set = procedureSet([turning, twin]);
  const kinds = (procedure: number) => set.linesOf(procedure).map((line) => set.lines.kinds[line]);
  const scene: AeroScene = { style, zoom: 9, size: [1000, 800], altitudeScale: 0, beforeId: undefined };

  it('are drawn as lines, and the published corner dotted below them in a paler colour', () => {
    set.choose(EVERYTHING);
    const [layer] = set.layers(scene, false);
    const marks = [...(layer!.props as unknown as { ways: { marks: Uint32Array } }).ways.marks].filter(
      Boolean,
    );
    const isDotted = marks.map((mark) => (mark & WAY_DOTTED) !== 0);
    expect(isDotted).toEqual([true, true, false, false, false, false, false, false]);
    const color = packedColor(style.procedures.kinds.sid!);
    expect(marks.map((mark) => mark >>> COLOR_SHIFT === color)).toEqual(isDotted.map((dotted) => !dotted));
    // Nobody flies there, so nothing says in which direction.
    for (const mark of marks) expect((mark & WAY_ARROWS) !== 0).toBe((mark & WAY_DOTTED) === 0);
  });

  it('are there only with the legs before and after them', () => {
    set.choose(EVERYTHING);
    expect(kinds(0)).toEqual(['solid', 'corner', 'turn', 'solid', 'corner', 'solid']);
    expect(set.draws('turn', null)).toBe(true);
    set.choose({ ...EVERYTHING, runways: ['XXAA/27'] });
    expect(kinds(0)).toEqual(['solid', 'corner', 'solid']);
    expect(set.draws('turn', null)).toBe(false);
    set.choose({ ...EVERYTHING, kinds: [] });
    expect([null, 0, 1].map((selected) => set.draws('turn', selected))).toEqual([false, true, false]);
  });

  it('are found under the pointer, and so are the corners', () => {
    set.choose({ ...EVERYTHING, runways: ['XXAA/09'] });
    const near = (longitude: number, latitude: number) =>
      set.near(new Finger(camera(13, { longitude, latitude }), [1000, 800], 0, 500, 400), 7, [], true).length;
    expect([near(9.985, 50.01), near(9.98, 50), near(10, 50.01)]).toEqual([1, 1, 1]);
    expect(near(9.99, 50.005)).toBe(0);
  });

  it('do not change what is published of the way', () => {
    set.choose(EVERYTHING);
    expect(set.placesOf(0)).toHaveLength(6);
    expect(set.table.wholeProcedure(0).parts.map(({ legs }) => legs[0]!.estimatedTurn)).toEqual([
      '210 kt',
      null,
      null,
    ]);
  });

  it('lead on without a break in the dots of the corner', () => {
    const { paths, lines } = set;
    const [before, after] = lines.kinds.flatMap((kind, i) => (kind === 'corner' ? [i] : []));
    const { distances } = paths.ways([before!, after!], () => 256);
    // Around both corners stand their neighbours: [neighbour, from, to, neighbour] twice.
    expect(distances[2]).toBeGreaterThan(distances[1]!);
    expect(distances[5]).toBe(0);
    const { distances: whole } = paths.ways([0, 1], () => 256);
    expect(whole[5]).toBe(whole[2]);
  });
});

describe('holding patterns', () => {
  /** Once around: from the fix to the south, back to the west, to the north, and on the inbound track to the fix. */
  const around = [
    [10, 50, 1500],
    [10.015, 49.98, 1500],
    [10, 49.96, 1500],
    [9.88, 49.96, 1500],
    [9.865, 49.98, 1500],
    [9.88, 50, 1500],
    [10, 50, 1500],
  ];
  const leg = (path: number[][], more = {}): ProcedureRow['legs'][number] => ({ type: 'TF', path, ...more });
  const waiting: ProcedureRow = {
    ...{ uid: 'wait', name: 'WAIT 1A', kind: 'star' },
    legs: [
      leg(
        [
          [9.7, 50.2, 1500],
          [10, 50, 1500],
        ],
        { end_fix: 'HOLD' },
      ),
      leg(around.slice(5), {
        ...{ type: 'HM', start_fix: 'HOLD', end_fix: 'HOLD', hold_speed_text: '230 kt' },
        lines: [{ kind: 'hold', path: around }],
      }),
      leg(
        [
          [10, 50, 1500],
          [10.3, 50, 900],
        ],
        { start_fix: 'HOLD', end_fix: 'NEXT' },
      ),
    ],
  };
  const set = procedureSet([waiting, { ...waiting, uid: 'twin', name: 'WAIT 2A' }]);
  set.choose(EVERYTHING);
  const flat: AeroScene = { style, zoom: 10, size: [1000, 800], altitudeScale: 0, beforeId: undefined };
  const waysOf = (layer: unknown) => (layer as { props: { ways: Ways } }).props.ways;

  it('are drawn once and below the ways, in a colour beside that of their kind', () => {
    const marks = [...waysOf(set.layers(flat, false)[0]).marks].filter(Boolean);
    const color = packedColor(style.procedures.kinds.star!);
    const beside = packedColor(holdColor(style, 'star'));
    expect(beside).not.toBe(color);
    expect(marks.map((mark) => mark >>> COLOR_SHIFT)).toEqual([
      ...Array.from({ length: 6 }, () => beside),
      color,
      color,
    ]);
    // They are lines, with one arrow on the way back. The other long edge is mostly also that of the way to the fix.
    expect(marks.some((mark) => (mark & (WAY_DOTTED | WAY_DASHED)) !== 0)).toBe(false);
    const arrows = marks.slice(0, 6).map((mark) => (mark & (WAY_ARROWS | WAY_MIDDLE_ARROW)) !== 0);
    expect(arrows).toEqual([false, false, true, false, false, false]);
  });

  it('are closed, and the way goes on past them', () => {
    const { paths, lines } = set;
    const [before, hold, after] = lines.ofLegs([0, 1, 2]);
    const corners = (line: number, i: number) =>
      Array.from(paths.ways([line], () => 256).corners.subarray(2 * i, 2 * i + 2));
    // Before the first corner stands the one before the last, and after the last one the second.
    expect(corners(hold!, 0)).toEqual(corners(hold!, around.length - 1));
    expect(corners(hold!, around.length + 1)).toEqual(corners(hold!, 2));
    // The neighbour of the leg before is the next leg, as if there were no hold.
    expect(corners(before!, 3)).toEqual(corners(after!, 2));
    expect(corners(after!, 0)).toEqual(corners(before!, 1));
  });

  it('are found under the pointer on their whole way', () => {
    const near = (longitude: number, latitude: number) =>
      set.near(new Finger(camera(12, { longitude, latitude }), [1000, 800], 0, 500, 400), 7, [], true).length;
    expect([near(9.94, 49.96), near(9.94, 50), near(9.8725, 49.97)]).toEqual([2, 2, 2]);
    expect(near(9.94, 49.98)).toBe(0);
  });

  it('do not carry the name, but the box and the uprights are around them', () => {
    expect(set.draws('hold', null)).toBe(true);
    expect(set.flownLinesOf(0).map((line) => set.lines.kinds[line])).toEqual(['solid', 'solid']);
    expect(set.boxOf(0)).toEqual([9.7, 49.96, 10.3, 50.2]);
    const [uprights] = set.emphasized(0, 'selected', { ...flat, altitudeScale: 1 });
    const feet = (uprights!.props as unknown as { data: number[][] }).data.map(([x, y]) => [x, y]);
    expect(feet).not.toContainEqual([9.88, 50]);
    expect(feet).toContainEqual([10, 50]);
  });

  it('stay a line of their inbound track if nothing else is known of them', () => {
    const { hold_speed_text: _, lines: _lines, ...track } = waiting.legs[1]!;
    const old = procedureSet([{ ...waiting, legs: [waiting.legs[0]!, track, waiting.legs[2]!] }]);
    old.choose(EVERYTHING);
    expect(old.draws('hold', null)).toBe(false);
    expect(old.linesOf(0).map((line) => old.lines.kinds[line])).toEqual(['solid', 'solid', 'solid']);
    const legs = (some: typeof set) => some.table.wholeProcedure(0).parts[0]!.legs;
    expect(legs(old)[1]!.estimatedHold).toBeNull();
    expect(legs(set)[1]!.estimatedHold).toEqual({ speed: '230 kt', isPublished: true });
    const free = { ...waiting, legs: [{ ...waiting.legs[1]!, hold_speed_from: 'icao' as const }] };
    expect(legs(procedureSet([free]))[0]!.estimatedHold!.isPublished).toBe(false);
  });

  it('are drawn also where the file has no line for their inbound track', () => {
    const { path: _, ...hold } = waiting.legs[1]!;
    const alone = procedureSet([{ ...waiting, legs: [waiting.legs[0]!, { ...hold, at: [10, 50] }] }]);
    alone.choose(EVERYTHING);
    expect(alone.linesOf(0)).toHaveLength(2);
    expect(alone.emphasized(0, 'selected', { ...flat, altitudeScale: 1 })).toHaveLength(2);
  });
});

describe('what is under the pointer', () => {
  const set = procedureSet(ALL);
  set.choose(EVERYTHING);
  const size = [1000, 800] as const;
  const near = (finger: Finger, selected: number[] = [], isShown = true) =>
    set.near(finger, 7, selected, isShown).map(({ procedure }) => ALL[procedure]!.uid);

  it('are all procedures whose line is near, also those that share it', () => {
    // The middle of the picture is on the common part.
    const at = (x: number, y: number) => new Finger(camera(9, { latitude: 50.4 }), size, 0, x, y);
    expect(near(at(500, 400))).toEqual(['dep', 'twin']);
    expect(near(at(506, 400))).toEqual(['dep', 'twin']);
    expect(near(at(510, 400))).toEqual([]);
  });

  it('are found where they are drawn in 3D', () => {
    const tilted = camera(9, { latitude: 50.4, pitch: 60 });
    // Its height lifts the line: the ground below it is not the place any more.
    const side = { ...tilted, bearing: 90 };
    expect(near(new Finger(side, size, 0, 500, 400))).toEqual(['dep', 'twin']);
    expect(near(new Finger(side, size, 10, 500, 400))).toEqual([]);
    let highest = 400;
    while (highest > 0 && near(new Finger(side, size, 10, 500, highest)).length === 0) highest--;
    expect(highest).toBeGreaterThan(200);
    expect(highest).toBeLessThan(390);
  });

  it('is the selected one also if the filter hides it, but nothing else that is hidden', () => {
    const hidden = procedureSet(ALL);
    hidden.choose({ ...EVERYTHING, kinds: [] });
    const finger = new Finger(camera(9, { latitude: 50.4 }), size, 0, 500, 400);
    expect(hidden.near(finger, 7, [], true)).toEqual([]);
    expect(hidden.near(finger, 7, [1], true).map(({ procedure }) => procedure)).toEqual([1]);
    expect(near(finger, [1], false)).toEqual(['twin']);
  });

  it('is found on both sides of the 180th meridian where a line is cut there, and nowhere else', () => {
    const line: ProcedureRow = {
      uid: 'x',
      legs: [
        {
          path: [
            [179.4, -17],
            [180, -17],
            [-180, -17],
            [-179.4, -17],
          ],
          path_starts: [0, 2],
        },
      ],
    };
    const cut = procedureSet([line]);
    cut.choose(EVERYTHING);
    const foundAt = (longitude: number) =>
      cut.near(new Finger(camera(9, { longitude, latitude: -17 }), size, 0, 500, 400), 7, [], true).length;
    expect([179.6, 179.9, -179.9, -179.6].map(foundAt)).toEqual([1, 1, 1, 1]);
    expect([28, 0, -170].map(foundAt)).toEqual([0, 0, 0]);
  });

  it('is a line as far as it is drawn, also if it goes on behind the camera', () => {
    const line = (corners: number): ProcedureRow => ({
      uid: `x${corners}`,
      legs: [{ path: Array.from({ length: corners }, (_, i) => [10, 48.5 + (4 * i) / (corners - 1)]) }],
    });
    const both = procedureSet([line(2), line(300)]);
    both.choose(EVERYTHING);
    for (const zoom of [9, 10, 11])
      for (const y of [320, 400, 790]) {
        const finger = new Finger(camera(zoom, { pitch: 60 }), size, 0, 503, y);
        expect(both.near(finger, 7, [], true).map(({ procedure }) => procedure)).toEqual([0, 1]);
      }
    const beside = new Finger(camera(10, { pitch: 60 }), size, 0, 530, 400);
    expect(both.near(beside, 7, [], true)).toEqual([]);
  });

  it('is found on the other side of the 180th meridian', () => {
    const line: ProcedureRow = {
      uid: 'x',
      legs: [
        {
          path: [
            [-179.9, -1],
            [-179.9, 1],
          ],
        },
      ],
    };
    const far = procedureSet([line]);
    far.choose(EVERYTHING);
    const x = 500 + (0.2 * 512 * 2 ** 9) / 360;
    const finger = new Finger(camera(9, { longitude: 179.9, latitude: 0 }), size, 0, x, 400);
    expect(far.near(finger, 7, [], true)).toHaveLength(1);
  });
});

describe('the names', () => {
  it.each([
    ['at_or_above', '4000 ft MSL', null, '≥ 4000 ft'],
    ['at_or_below', null, 'FL 110', '≤ FL 110'],
    ['at_or_below', '5000 ft MSL', null, '≤ 5000 ft'],
    ['at', '3000 ft MSL', '3000 ft MSL', '3000 ft'],
    ['between', '4000 ft MSL', 'FL 110', '4000 ft to FL 110'],
    [null, '4187 ft MSL', null, 'calculated 4187 ft'],
    ['at', null, null, null],
  ] as const)('of heights: %s %s %s is %s', (rule, lower, upper, label) =>
    expect(heightLabel(rule, lower, upper)).toBe(label),
  );

  const set = procedureSet(ALL);
  set.choose(EVERYTHING);
  const room = (zoom: number) => ({
    ...{ style, region: new Region(camera(zoom)), board: new LabelBoard(flatMap(zoom)) },
  });

  it('stand on each line that is long enough, and again on a long way', () => {
    const names = (zoom: number) => procedureNames(set, room(zoom)).map(({ text }) => text);
    expect(names(9).toSorted()).toEqual(['ECHO', 'ILS RWY 09', 'NORTH 10B', 'NORTH 1A']);
    expect(names(10).toSorted()).toEqual(['ECHO', 'ILS RWY 09', 'NORTH 10B', 'NORTH 1A', 'NORTH 1A']);
    // From farther away only those of flights by sight, which are few.
    expect(names(8.5)).toEqual(['ECHO']);
    expect(names(4)).toEqual([]);
    // Unless there are few of all kinds.
    const few = procedureNames(set, room(8), true).map(({ text }) => text);
    expect(few.toSorted()).toEqual(['NORTH 10B', 'NORTH 1A']);
    expect(procedureNames(set, room(7.5), true)).toEqual([]);
  });

  it('of fixes are there once, with what is published of them', () => {
    const fixes = fixesOf(set, [0, 1, 2, 3]);
    expect(fixes.map(({ name, height, speed }) => [name, height, speed])).toEqual([
      [null, '≥ 1000 ft', null],
      ['COMMON', null, null],
      ['NORTH', 'FL 100', 'max 220 kt'],
    ]);
    expect(fixes[2]!.at).toEqual([10, 50.6, 3000]);
    // A fix alone has the height, and the leg after it the line.
    const legs = chosenLegs(set.table, 4);
    expect(fixesOf(set, legs).map(({ name, height }) => [name, height])).toEqual([
      ['START', 'calculated 4000 ft'],
      ['RW09', null],
    ]);
  });

  it('of fixes leave out the speed that holds only in a hold', () => {
    const at: [number, number] = [10, 50];
    const speeds = (...legs: ProcedureRow['legs']) =>
      fixesOf(
        procedureSet([{ uid: 'a', legs }]),
        legs.map((_, i) => i),
      ).map(({ name, speed }) => [name, speed]);
    const to = { type: 'TF', end_fix: 'HOLD', at };
    const wait = { ...to, type: 'HM', speed_text: 'max 230 kt' };
    expect(speeds(to, wait)).toEqual([['HOLD', null]]);
    expect(speeds({ ...to, speed_text: 'max 250 kt' }, wait)).toEqual([['HOLD', 'max 250 kt']]);
    expect(speeds(wait, { ...to, speed_text: 'max 250 kt' })).toEqual([['HOLD', 'max 250 kt']]);
  });

  it('have the symbol of a waypoint, in a circle where one has to fly over it', () => {
    const turns = procedureSet([turning]);
    const places = (runways: string[] | null) => {
      turns.choose({ ...EVERYTHING, runways });
      return selectedLabels(turns, 0, room(9)).symbols.map(({ symbol }) => symbol);
    };
    expect(places(['XXAA/09'])).toEqual(['waypoint', 'dot']);
    expect(places(['XXAA/27'])).toEqual(['fly_over', 'dot']);
    // One of the ways leads over it.
    expect(places(null)).toEqual(['fly_over', 'dot']);
  });

  it('believe the line that leads to a fix, not the next part that repeats it', () => {
    const [first, second] = [turning.legs[0]!, turning.legs[2]!];
    const again = { part: 1, end_fix: 'CORNER', at: [10, 50] as [number, number], fly_over: true };
    const flyOver = (...legs: ProcedureRow['legs']) =>
      fixesOf(
        procedureSet([{ uid: 'a', legs }]),
        legs.map((_, i) => i),
      ).find(({ name }) => name === 'CORNER')!.flyOver;
    expect(flyOver(first, again)).toBe(false);
    expect(flyOver(again, first)).toBe(false);
    expect(flyOver({ ...first, fly_over: undefined }, again)).toBe(true);
    expect(flyOver({ ...first, fly_over: true }, first, second)).toBe(true);
  });

  it('do not lie on an estimated turn, nor on the corner that it cuts off', () => {
    // The first way from the other side, so that the turn lies to the right of its fix.
    const mirrored = (path: number[][]) => path.map(([x, ...rest]) => [20 - x!, ...rest]);
    const legs = [turning.legs[0]!, turning.legs[2]!].map((leg) => ({
      ...{ ...leg, path: mirrored(leg.path!) },
      lines: leg.lines!.map((line) => ({ ...line, path: mirrored(line.path) })),
      turns: leg.turns?.map(({ path }) => ({ next: 1, path: mirrored(path) })),
    }));
    const pieces = (rows: ProcedureRow['legs']) => {
      const turns = procedureSet([{ uid: 'a', name: 'WEST 1A', kind: 'star', legs: rows }]);
      turns.choose(EVERYTHING);
      const { pieces: found } = selectedLabels(turns, 0, room(9));
      return ['CORNER', 'WEST 1A'].map((name) => found.find(({ text }) => text === name)!);
    };
    const [fix, name] = pieces(legs);
    expect(fix!.align).toBe('end');
    expect(name!.at[0]).toBeGreaterThan(10.12);
    // Without a turn there is nothing to hide, so the name has its usual place.
    const [, usual] = pieces(legs.map((leg) => ({ ...leg, lines: undefined, turns: undefined })));
    expect(usual!.at[0]).toBeLessThan(10.12);
  });

  it('are not there twice where a point of a set lies at the same place', () => {
    const symbol = (name: string, longitude: number, metres?: number) => ({
      ...{ at: [longitude, 50, metres] as [number, number, number?], symbol: name as 'dot', size: 16 },
    });
    const piece = (text: string, longitude: number) => ({
      ...{ at: [longitude, 50, 0] as [number, number, number], text, offset: [0, 0] as [number, number] },
      ...{ align: 'start' as const, size: 11, color: [0, 0, 0] as [number, number, number] },
    });
    const fixes = {
      symbols: [symbol('fly_over', 10, 900), symbol('dot', 11, 900), symbol('dot', 12)],
      pieces: [piece('KNOWN', 10)],
    };
    const points = {
      symbols: [symbol('waypoint', 10.0001), symbol('report', 11), symbol('waypoint', 13)],
      pieces: [piece('KNOWN', 10.0001), piece('OTHER', 13)],
    };
    const { symbols, pieces } = mergedPlaces(fixes, points, { symbols: [], pieces: [] });
    expect(symbols.map((entry) => [entry.symbol, entry.at[0], entry.at[2]])).toEqual([
      ['fly_over', 10, 900],
      // Nothing is known of the fix, but the point says what it is.
      ['report', 11, 900],
      ['dot', 12, undefined],
      ['waypoint', 13, undefined],
    ]);
    expect(pieces.map(({ text }) => text)).toEqual(['KNOWN', 'OTHER']);

    // A navaid keeps its symbol, as on charts, with a circle where one has to fly over it.
    const beacons = {
      symbols: [symbol('vor_dme', 10.0001), symbol('ndb', 12), symbol('dme', 14)],
      pieces: [piece('KNOWN', 10.0001), piece('BEACON', 14)],
    };
    const all = mergedPlaces(fixes, points, beacons);
    expect(all.symbols.map((entry) => [entry.symbol, entry.at[0], entry.at[2]])).toEqual([
      ['vor_dme', 10, 900],
      ['ndb', 12, undefined],
      ['dme', 14, undefined],
      ['ring', 10, 900],
      ['report', 11, 900],
      ['waypoint', 13, undefined],
    ]);
    expect(all.pieces.map(({ text }) => text)).toEqual(['KNOWN', 'BEACON', 'OTHER']);
  });

  it('of the selected procedure do not cover each other', () => {
    const { symbols, pieces } = selectedLabels(set, 0, room(9));
    expect(symbols).toHaveLength(3);
    expect(pieces.map(({ text }) => text)).toEqual(
      expect.arrayContaining(['NORTH 1A', 'COMMON', 'NORTH', 'FL 100', 'max 220 kt']),
    );
    const far = selectedLabels(set, 0, room(2));
    expect(far.pieces.length).toBeLessThan(pieces.length);
  });
});

describe('procedures of the page', () => {
  function setup(rows: ProcedureRow[], view: Partial<AeroView> = {}, more: Partial<AeroSetInfo> = {}) {
    const drawn = rows.filter(({ legs }) => legs.some(({ path }) => path)).length;
    const info = setInfo(SET, {
      counts: { airspaces: 0, navaids: 0, points: 0, procedures: rows.length, rejected: 0, warnings: 0 },
      kinds: [],
      procedures: [{ kind: 'sid', procedures: rows.length, drawn }],
      ...more,
    });
    let sets = [info];
    const bytes = procedureBytes(rows);
    const api = {
      aero: async () => ({ online: true, sources: [], sets, damaged: [], countries: [] }),
      aeroTable: vi.fn(async (_set: string, kind: string) => {
        if (kind === 'procedures') return bytes.procedures;
        if (kind === 'procedure_lines') return bytes.lines;
        return kind === 'procedure_legs' ? bytes.legs : airspaceBytes([]);
      }),
      aeroPlaces: async () =>
        tableBytes([
          {
            ...{ airport: 'XXAA', iata: null, kind: 'large', name: 'Test', municipality: null },
            ...{ longitude: 10, latitude: 50 },
          },
        ]),
    };
    const initial = initialState();
    const store = createStore<ViewerState>({
      ...{ ...initial, camera: camera(9, { latitude: 50.4 }) },
      aero: { ...initial.aero, sets: [SET], ...view },
    });
    const parts = {
      ...{ api: api as unknown as Api, store, style: () => style },
      ...{
        flyTo: vi.fn(),
        reveal: vi.fn(),
        arrived: vi.fn(),
        redraw: vi.fn(),
        onChange: vi.fn(),
        onError: vi.fn(),
      },
    };
    const aero = new Aero(parts);
    store.subscribe(['aero', 'altitude', 'filter'], (_, changed) => aero.stateChanged(changed));
    const settled = () => new Promise((resolve) => setTimeout(resolve, 5));
    const scene: AeroScene = { style, zoom: 9, size: [1000, 800], altitudeScale: 0, beforeId: undefined };
    return {
      ...{ aero, api, store, parts, settled, scene },
      show: (change: Partial<AeroView>) => store.set({ aero: { ...store.get().aero, ...change } }),
      replaceSets: (now: AeroSetInfo[]) => void (sets = now),
      start: async () => {
        await aero.reload();
        await settled();
      },
      ids: (now = scene) => aero.layers(now).lines.map(({ id }) => id),
    };
  }
  const ref = { set: SET, uid: 'dep', name: 'NORTH 1A' };
  const names = (list: { name: string }[]) => list.map(({ name }) => name);

  it('are counted and listed', async () => {
    const { aero, start, show, settled } = setup(ALL);
    await start();
    expect(aero.shownProcedures).toBe(3);
    expect(names(aero.proceduresOf('XXAA'))).toEqual(['ILS RWY 09', 'NORTH 1A', 'NORTH 10B']);
    expect(names(aero.proceduresOf(null))).toEqual(['ECHO']);
    aero.procedureAirports();
    await settled();
    expect(aero.procedureAirports()).toEqual([
      {
        ...{ code: 'XXAA', name: 'Test', procedures: 2, drawn: 2 },
        runways: [
          { name: '09', procedures: 1 },
          { name: '27', procedures: 1 },
        ],
      },
      { code: 'XXBB', name: null, procedures: 1, drawn: 0, runways: [{ name: '18', procedures: 1 }] },
      { code: null, name: null, procedures: 1, drawn: 1, runways: [] },
    ]);
    show({ procedureAirports: ['XXAA'] });
    expect(Object.fromEntries(aero.procedureCounts())).toEqual({ sid: 2, approach: 1, vfr_route: 1 });
    expect(aero.shownProcedures).toBe(3);
    show({ procedures: false });
    expect([aero.shownProcedures, aero.procedureAirports(), aero.isShown]).toEqual([0, [], false]);
  });

  it('are found by name, airport and fix', async () => {
    const { aero, start } = setup(ALL);
    await start();
    const find = (text: string) => names(aero.findProcedures(text, 9).procedures);
    expect(find('north1')).toEqual(['NORTH 1A', 'NORTH 10B']);
    expect(find('North 1a')).toEqual(['NORTH 1A']);
    expect(find('xxbb')).toEqual(['OLD 2C']);
    expect(find('start')).toEqual(['ILS RWY 09']);
    expect(find('xxaa common')).toEqual(['NORTH 1A', 'NORTH 10B']);
    expect(find(' ')).toEqual([]);
    expect(aero.findProcedures('n', 1).more).toBeGreaterThan(0);
  });

  it('are given whole, and flown to, also by the airport if there is no path', async () => {
    const { aero, start, parts, settled } = setup(ALL, { sets: [] });
    await start();
    expect((await aero.getProcedure(ref))!.parts).toHaveLength(3);
    expect(await aero.getProcedure({ ...ref, uid: 'nix', name: 'nix' })).toBeNull();
    aero.flyToProcedure(ref);
    await settled();
    // With the heights of the line, which a tilted view needs.
    expect(parts.flyTo).toHaveBeenLastCalledWith(
      [9.95, 50, 10.1, 50.6],
      expect.arrayContaining([
        [10, 50, 100],
        [10, 50.6, 3000],
      ]),
    );
    aero.flyToProcedure({ set: SET, uid: 'words', name: 'OLD 2C' });
    await settled();
    // The airport of that one is not in the list.
    expect(parts.flyTo).toHaveBeenCalledTimes(1);
  });

  it('are at a place of the last picture', async () => {
    const { aero, start, scene } = setup(ALL);
    await start();
    expect(aero.proceduresAt(500, 400)).toEqual([]);
    aero.layers(scene);
    expect(names(aero.proceduresAt(500, 400))).toEqual(['NORTH 1A', 'NORTH 10B']);
    expect(aero.proceduresAt(700, 400)).toEqual([]);
  });

  it('stand out when they are selected, and an airspace is not selected at the same time', async () => {
    const { aero, start, show, store, ids, scene } = setup(ALL);
    await start();
    expect(ids()).toEqual([`procedures:${SET}-lines`]);
    const others = () => aero.layers(scene).lines[0]!.props as unknown as { opacity: number; pale: number };
    const usual = others();
    expect(usual.pale).toBe(0);
    show({ selectedProcedure: { ...ref, uid: 'app', name: 'ILS RWY 09' } });
    expect(ids()).toContain(`procedures:${SET}-selected`);
    // Paler themselves: with opacity alone, many that lie on each other would be bright again.
    expect(others().pale).toBeGreaterThan(0.5);
    expect(others().opacity).toBeLessThan(usual.opacity);
    expect(ids({ ...scene, altitudeScale: 5 })).toContain(`procedures:${SET}-uprights`);
    const airspace = { set: SET, uid: 'a', name: 'A' };
    show({ selected: airspace });
    expect(store.get().aero).toMatchObject({ selected: airspace, selectedProcedure: null });
    show({ selectedProcedure: ref });
    expect(store.get().aero).toMatchObject({ selected: null, selectedProcedure: ref });
    aero.highlightProcedure(ref);
    expect(ids().filter((id) => id.endsWith('highlighted'))).toEqual([]);
    show({ selectedProcedure: null });
    expect(ids()).toContain(`procedures:${SET}-highlighted`);
  });

  it('stay as they are if the selected one has no line', async () => {
    const { aero, start, show, scene } = setup(ALL);
    await start();
    const look = () => {
      const { lines, labels } = aero.layers(scene);
      return [lines[0]!.props.opacity, labels.length];
    };
    const before = look();
    show({ selectedProcedure: { set: SET, uid: 'words', name: 'OLD 2C' } });
    expect(look()).toEqual(before);
    show({ selectedProcedure: ref });
    expect(look()[0]).not.toBe(before[0]);
  });

  it('have their names from farther away if they are few, or of a chosen airport', async () => {
    const many = Array.from({ length: 41 }, (_, i) => ({ ...departure, uid: `d${i}`, name: `NORTH ${i}` }));
    const { aero, start, show, store, scene } = setup(many);
    store.set({ camera: camera(8.2, { latitude: 50.4 }) });
    await start();
    const hasNames = () => aero.layers(scene).labels.length > 0;
    expect(hasNames()).toBe(false);
    show({ procedureAirports: ['XXAA'] });
    expect(hasNames()).toBe(true);
    const few = setup(many.slice(1));
    few.store.set({ camera: camera(8.2, { latitude: 50.4 }) });
    await few.start();
    expect(few.aero.layers(scene).labels.length).toBeGreaterThan(0);
  });

  it('keep their buffers until the choice or the style changes', async () => {
    const { aero, start, show, scene } = setup(ALL);
    await start();
    const ways = (now = scene) => (aero.layers(now).lines[0]!.props as unknown as { ways: object }).ways;
    const first = ways();
    expect(ways({ ...scene, altitudeScale: 3 })).toBe(first);
    show({ labels: false });
    expect(ways()).toBe(first);
    show({ procedureKinds: ['approach'] });
    expect(ways()).not.toBe(first);
    const marks = (ways() as { marks: Uint32Array }).marks.filter((mark) => mark);
    for (const mark of marks) expect(mark & (WAY_ARROWS | WAY_DASHED)).toBe(WAY_ARROWS);
  });

  it('say whether turns are estimated, as long as they are on the map', async () => {
    const { aero, start, show } = setup([turning]);
    await start();
    expect(aero.estimatesTurns).toBe(true);
    show({ procedureKinds: ['star'] });
    expect(aero.estimatesTurns).toBe(false);
    show({ selectedProcedure: { set: SET, uid: 'turning', name: '' } });
    expect(aero.estimatesTurns).toBe(true);
    show({ procedures: false });
    expect(aero.estimatesTurns).toBe(false);
  });

  it('come on the map with a new set, whatever was chosen', async () => {
    const hidden = {
      sets: [],
      procedures: false,
      procedureKinds: ['sid' as const],
      procedureAirports: ['XXBB'],
    };
    const { aero, start, store, replaceSets } = setup([route], hidden);
    replaceSets([]);
    await start();
    const info = setInfo(SET, {
      ...{ added: true, box: [10, 50, 11, 51], kinds: [] },
      counts: { airspaces: 0, navaids: 0, points: 2, procedures: 1, rejected: 0, warnings: 0 },
      procedures: [{ kind: 'vfr_route', procedures: 1, drawn: 1 }],
      pointKinds: [{ kind: 'vfr', points: 2 }],
    });
    replaceSets([info]);
    await aero.reload();
    expect(store.get().aero).toMatchObject({
      ...{ sets: [SET], procedures: true, procedureKinds: ['sid', 'vfr_route'], procedureAirports: null },
      points: true,
    });
  });

  it('come with points that can be found, asked and flown to', async () => {
    const counts = { airspaces: 0, navaids: 0, points: 3, procedures: 1, rejected: 0, warnings: 0 };
    const { aero, api, start, scene, parts, show } = setup([route], { points: true }, { counts });
    const tables = api.aeroTable.getMockImplementation()!;
    const point = (name: string, longitude: number, compulsory: boolean | null, more = {}) => ({
      ...{ uid: name, name, kind: 'vfr', ident: null, airports: 'XXAA/XXBB', compulsory, remarks: null },
      ...{ longitude, latitude: 50.4 },
      ...more,
    });
    const rows = [
      point('NOVEMBER 1', 10, null, { ident: 'N1', remarks: 'Church' }),
      point('NOVEMBER 2', 10.2, true),
      point('VONEX', 9.8, true, { kind: 'ifr', airports: null }),
    ];
    api.aeroTable.mockImplementation(async (set, kind) =>
      kind === 'points' ? tableBytes(rows) : tables(set, kind),
    );
    await start();
    expect(aero.pointsAt(500, 400)).toEqual([]);
    aero.layers(scene);
    const [found, ...others] = aero.pointsAt(505, 400);
    expect(others).toEqual([]);
    expect(found).toEqual({
      ...{ set: SET, uid: 'NOVEMBER 1', name: 'NOVEMBER 1', ident: 'N1', kind: 'vfr', compulsory: null },
      ...{ airports: ['XXAA', 'XXBB'], remarks: 'Church', longitude: 10, latitude: 50.4 },
    });
    expect(aero.pointsAt(515, 400)).toEqual([]);
    expect(aero.pointsAt(500 - (0.2 * 512 * 2 ** 9) / 360, 400)).toEqual([]);
    const find = (text: string, limit = 9) => names(aero.findPoints(text, limit).points);
    expect(find('november')).toEqual(['NOVEMBER 1', 'NOVEMBER 2']);
    expect(find('n1')).toEqual(['NOVEMBER 1']);
    expect(find('xxbb 2')).toEqual(['NOVEMBER 2']);
    expect(aero.findPoints('o', 1)).toMatchObject({ points: [{}], more: 2 });
    aero.flyToPoint(found!);
    expect(parts.flyTo.mock.lastCall![0][1]).toBeCloseTo(50.35);
    // Which triangles the legend has to explain.
    expect(aero.vfrReports).toEqual([true, null]);
    show({ pointKinds: ['ifr'] });
    expect([aero.vfrReports, aero.pointsAt(500, 400)]).toEqual([[], []]);
  });

  it('leave the names of the points between them where they are', async () => {
    const counts = { airspaces: 0, navaids: 0, points: 1, procedures: 1, rejected: 0, warnings: 0 };
    const { aero, api, start, scene } = setup([route], { points: true }, { counts });
    const tables = api.aeroTable.getMockImplementation()!;
    // Where the route would have its name.
    const point = { name: 'BRIDGE', kind: 'vfr', ident: null, airports: null, compulsory: true };
    api.aeroTable.mockImplementation(async (set, kind) =>
      kind === 'points' ? tableBytes([{ ...point, longitude: 10.4, latitude: 50 }]) : tables(set, kind),
    );
    await start();
    const layer = aero.layers(scene).labels.find(({ id }) => id.endsWith('-text'))!;
    const texts = (layer.props as unknown as { data: { text: string }[] }).data.map(({ text }) => text);
    expect(texts).toContain('BRIDGE');
  });

  it('are not asked for if the set has none', async () => {
    const counts = { airspaces: 0, navaids: 0, points: 0, procedures: 0, rejected: 0, warnings: 0 };
    const { api, start } = setup([], {}, { counts, procedures: [] });
    await start();
    expect(api.aeroTable.mock.calls.map(([, kind]) => kind)).toEqual([]);
  });
});
