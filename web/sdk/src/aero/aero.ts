import type { Layer } from '@deck.gl/core';
import { type Box, boxAround } from '../state.ts';
import { equal } from '../store.ts';
import type { Camera, ResolvedStyle, ViewerState } from '../types.ts';
import { AirspaceSet, type Emphasis, outlineLevel } from './airspaceSet.ts';
import { AirspaceTable } from './airspaceTable.ts';
import { flatMap, LabelBoard, tiltedMap } from './board.ts';
import { type Choice, chosenVolumes, countAirspaces } from './choice.ts';
import { DEFAULT_KINDS, DEFAULT_PROCEDURE_KINDS, POINT_KINDS } from './kinds.ts';
import { airspaceLabels, type Labels, LABELS_FROM, labelLayers } from './labels.ts';
import { LineTable } from './lineTable.ts';
import { Loads } from './loads.ts';
import { type AeroLayers, type AeroParts, type AeroScene, NO_LAYERS } from './parts.ts';
import { Airports, navaids, type Places, Points } from './places.ts';
import { mergedPlaces } from './procedureLabels.ts';
import { type EmphasizedProcedure, Procedures } from './procedures.ts';
import { ProcedureSet } from './procedureSet.ts';
import { ProcedureTable } from './procedureTable.ts';
import { Region } from './region.ts';
import { runwayLayers, Runways, type Strip } from './runways.ts';
import { type PlacedSymbol, symbolColors, symbolLayer, symbolSheet } from './symbols.ts';
import type {
  AeroAnswer,
  AeroApi,
  AeroIssue,
  AeroSetInfo,
  AeroView,
  AirportPlace,
  Airspace,
  AirspaceRef,
  PointKind,
  PointPlace,
  Procedure,
  ProcedureRef,
} from './types.ts';

/** Around an airport, so that its runways and the way to them can be seen, and around a point. */
const AIRPORT_BOX = 0.05;

/** In 3D every movement of the camera changes which names cover each other. So long they wait until they are chosen anew. */
const NAMES_WAIT_MS = 150;

/** Names, symbols and runways of one region. */
interface Marks {
  region: Region;
  style: ResolvedStyle;
  altitudeScale: number;
  labels: Labels;
  symbols: PlacedSymbol[];
  strips: Strip[];
}

/** The aeronautical data: loads what the state wants to see, applies the filters, and draws it. */
export class Aero implements AeroApi {
  answer: AeroAnswer | null = null;
  private readonly parts: AeroParts;
  private readonly listeners = new Set<() => void>();
  private readonly loads: Loads;
  /** Names of what somebody waits for, beside the things on the map. */
  private readonly pinned = new Set<string>();
  private readonly stopCamera: () => void;
  private asked: Promise<void> = Promise.resolve();
  private destroyed = false;

  /** How often the server was asked for the list of sets. */
  private questions = 0;
  /** What was applied last. */
  private applied: Pick<ViewerState, 'aero' | 'altitude' | 'filter'> | null = null;
  private chosen: Choice | null = null;
  /** The sets with airspaces on the map, in the order of the state. */
  private shown: AirspaceSet[] = [];
  private navaids: Places[] = [];
  private points: Points[] = [];
  private readonly procedures = new Procedures();
  private airports: Airports | null = null;
  private runways: Runways | null = null;
  /** Somebody has searched for an airport or wants to know the names of some, so the list stays. */
  private needsAirports = false;
  private emphases: { emphasis: Emphasis; set: AirspaceSet; airspace: number }[] = [];
  private highlighted: AirspaceRef | null = null;
  private highlightedProcedure: ProcedureRef | null = null;

  private marks: Marks | null = null;
  private waiting: ReturnType<typeof setTimeout> | null = null;
  private drawn: { scene: AeroScene; layers: AeroLayers } | null = null;
  /** Of the last picture. */
  private scene: AeroScene | null = null;
  private sheet: { style: ResolvedStyle; canvas: HTMLCanvasElement } | null = null;

  constructor(parts: AeroParts) {
    this.parts = parts;
    this.loads = new Loads(
      () => this.apply(),
      // The second line of a name is for the program.
      (error, name) => parts.onError(error, `Aeronautical data could not be loaded: ${name.split('\n')[0]}`),
    );
    this.stopCamera = parts.store.subscribe(['camera'], ({ camera }) => {
      if (!this.marks) return;
      if (!this.marks.region.fits(camera)) parts.redraw();
      else if (this.marks.altitudeScale > 0) this.chooseMarksSoon();
    });
  }

  // ---------------------------------------------------------------- what there is

  /** Asks the server for the list of sets. Called at the start and whenever it may have changed. */
  reload(): Promise<void> {
    const question = ++this.questions;
    this.asked = this.ask(() => question === this.questions);
    return this.asked;
  }

  /** Answers can overtake each other, and only the last one says how it is now. The others wait for it. */
  private async ask(isLast: () => boolean): Promise<void> {
    try {
      const answer = await this.parts.api.aero();
      if (this.destroyed) return;
      if (!isLast()) return await this.asked;
      const before = this.answer;
      this.answer = answer;
      this.loads.retry();
      if (before) this.showNew(before.sets, answer.sets);
      this.apply();
    } catch (error) {
      if (!this.destroyed && isLast()) this.parts.onError(error, 'The list of aeronautical data is missing');
    }
  }

  async show(id: string): Promise<void> {
    await this.reload();
    if (!this.destroyed && !this.parts.store.get().aero.sets.includes(id))
      this.bring(this.answer?.sets.filter((set) => set.id === id) ?? []);
  }

  /** Who has just downloaded or added a set wants to see it, instead of the older one of the same country. */
  private showNew(before: AeroSetInfo[], now: AeroSetInfo[]): void {
    this.bring(now.filter(({ id }) => !before.some((set) => set.id === id)));
  }

  private bring(added: AeroSetInfo[]): void {
    if (added.length === 0) return;
    const { store } = this.parts;
    const { aero } = store.get();
    const others = aero.sets.filter((id) => !added.some((set) => origin(set.id) === origin(id)));
    // Of two new dates the newest, which is the first in the list.
    const newest = added.filter(({ id }, i) => added.findIndex((set) => origin(set.id) === origin(id)) === i);
    const view = newest.reduce(withSet, aero);
    store.set({ aero: { ...view, sets: [...others, ...newest.map(({ id }) => id)] } });
    // An own file can be anywhere, and small. A country that was downloaded is known to be where it is.
    const own = newest.find((set) => set.added && set.box);
    const box = boxOf(newest);
    if (own) this.parts.reveal(own.box!);
    else if (box) this.parts.arrived(box);
  }

  /** Around all sets that are switched on; null without any. */
  get box(): Box | null {
    return boxOf(this.parts.store.get().aero.sets.flatMap((id) => this.infoOf(id) ?? []));
  }

  /** The set with this id. If it is gone, the newest one of the same source and country takes its place. */
  private infoOf(id: string): AeroSetInfo | null {
    const sets = this.answer?.sets ?? [];
    return sets.find((set) => set.id === id) ?? sets.find((set) => origin(set.id) === origin(id)) ?? null;
  }

  get missing(): readonly string[] {
    if (!this.answer) return [];
    return this.parts.store.get().aero.sets.filter((id) => this.infoOf(id) === null);
  }

  get loading(): boolean {
    return this.loads.isBusy;
  }

  // ---------------------------------------------------------------- state

  /** The viewer calls this after a change of the state. */
  stateChanged(_changed: ReadonlySet<keyof ViewerState>): void {
    const { aero, altitude, filter } = this.parts.store.get();
    const { applied } = this;
    const isSame =
      applied &&
      aero === applied.aero &&
      altitude === applied.altitude &&
      filter.area === applied.filter.area;
    if (!isSame) this.apply();
  }

  /** Brings the map in line with the state and with what is loaded, and loads what is missing. */
  private apply(): void {
    if (this.destroyed) return;
    const { store } = this.parts;
    const { aero } = store.get();
    // This comes back here with the new state.
    if (aero.selected && aero.selectedProcedure)
      return store.set({ aero: { ...aero, ...this.lastSelected(aero) } });
    const infos = [...new Set(aero.sets.map((id) => this.infoOf(id)).filter((info) => info !== null))];
    if (this.answer) {
      const sets = [...new Set(aero.sets.map((id) => this.infoOf(id)?.id ?? id))];
      // This comes back here with the new state.
      if (!equal(sets, aero.sets)) store.set({ aero: { ...aero, sets } });
    }
    this.applied = store.get();

    const needed = new Set<string>();
    const get = <T>(name: string, load: (signal: AbortSignal) => Promise<T>): T | null => {
      needed.add(name);
      return this.loads.get(name, load);
    };
    const airspacesOf = (info: AeroSetInfo) => get(...this.airspacesOf(info));
    const proceduresOf = (info: AeroSetInfo) => get(...this.proceduresOfSet(info));
    const placesOf = <T extends Places>(
      kind: 'navaids' | 'points',
      read: (set: string, bytes: Uint8Array) => T,
    ): T[] =>
      infos
        .filter((info) => aero[kind] && info.counts[kind] > 0)
        .map((info) =>
          get(`${info.title}, ${kind}\n${info.id} ${info.version}`, async (signal) =>
            read(info.id, await this.parts.api.aeroTable(info.id, kind, info.version, signal)),
          ),
        )
        .filter((places) => places !== null);

    const withAirspaces = aero.airspaces ? infos.filter(({ counts }) => counts.airspaces > 0) : [];
    this.shown = withAirspaces.map(airspacesOf).filter((set) => set !== null);
    const choice = this.choice(aero);
    if (!equal(choice, this.chosen)) this.chosen = choice;
    for (const set of this.shown) set.choose(this.chosen!);
    this.navaids = placesOf('navaids', navaids);
    this.points = placesOf('points', (set, bytes) => new Points(set, bytes));
    const withProcedures = aero.procedures ? infos.filter(({ counts }) => counts.procedures > 0) : [];
    this.procedures.show(
      withProcedures.map(proceduresOf).filter((set) => set !== null),
      aero,
    );
    const airports = aero.airports || this.needsAirports ? get('airports', this.loadAirports) : null;
    this.airports = airports;
    this.runways = aero.runways ? get('runways', this.loadRunways) : null;

    for (const [, ref] of this.wantedEmphases()) {
      const info = ref && this.infoOf(ref.set);
      if (info) airspacesOf(info);
    }
    for (const [, ref] of this.wantedProcedures()) {
      const info = ref && this.infoOf(ref.set);
      if (info) proceduresOf(info);
    }
    this.loads.keep(new Set([...needed, ...this.pinned]));
    this.changed();
  }

  private changed(): void {
    this.marks = null;
    this.emphasize();
    this.parts.onChange();
    for (const listener of [...this.listeners]) listener();
  }

  private wantedEmphases(): [Emphasis, AirspaceRef | null][] {
    const { aero, filter } = this.parts.store.get();
    const { area } = filter;
    return [
      ['filter', area && 'airspace' in area ? area.airspace : null],
      ['selected', aero.airspaces ? aero.selected : null],
      ['highlighted', this.highlighted],
    ];
  }

  /** Of an airspace and a procedure, the one that was chosen last. */
  private lastSelected({ selected, selectedProcedure }: AeroView): Partial<AeroView> {
    const isOld = equal(selectedProcedure, this.applied?.aero.selectedProcedure ?? null);
    return isOld ? { selected, selectedProcedure: null } : { selected: null, selectedProcedure };
  }

  private wantedProcedures(): [EmphasizedProcedure['emphasis'], ProcedureRef | null][] {
    const { aero } = this.parts.store.get();
    return [
      ['selected', aero.procedures ? aero.selectedProcedure : null],
      ['highlighted', this.highlightedProcedure],
    ];
  }

  /** Finds the procedures that stand out, as far as they are loaded. */
  private emphasizeProcedures(): void {
    const found: EmphasizedProcedure[] = [];
    for (const [emphasis, ref] of this.wantedProcedures()) {
      const info = ref && this.infoOf(ref.set);
      const set = info && this.loads.get(...this.proceduresOfSet(info));
      const procedure = set ? set.table.indexOf(ref!) : -1;
      const isNew = !found.some((other) => other.set === set && other.procedure === procedure);
      if (set && procedure >= 0 && isNew) found.push({ emphasis, set, procedure });
    }
    this.procedures.emphases = found;
  }

  /** Finds the airspaces that stand out, as far as they are loaded. One that is chosen twice is drawn once. */
  private emphasize(): void {
    const found: typeof this.emphases = [];
    for (const [emphasis, ref] of this.wantedEmphases()) {
      const info = ref && this.infoOf(ref.set);
      const set = info && this.loads.get(...this.airspacesOf(info));
      const airspace = set ? set.table.indexOf(ref!) : -1;
      const isNew = !found.some((other) => other.set === set && other.airspace === airspace);
      if (set && airspace >= 0 && isNew) found.push({ emphasis, set, airspace });
    }
    this.emphases = found;
    this.emphasizeProcedures();
    this.drawn = null;
    this.parts.redraw();
  }

  private choice({ kinds, classes }: AeroView): Choice {
    return { kinds: kinds ?? DEFAULT_KINDS, classes, altitude: this.parts.store.get().altitude };
  }

  /** Name and way of loading. */
  private airspacesOf({
    id,
    title,
    version,
  }: AeroSetInfo): [string, (signal: AbortSignal) => Promise<AirspaceSet>] {
    return [
      `${title}, airspaces\n${id} ${version}`,
      async (signal) => {
        const bytes = await this.parts.api.aeroTable(id, 'airspaces', version, signal);
        return new AirspaceSet(new AirspaceTable(id, bytes), signal, () => {
          this.drawn = null;
          this.parts.redraw();
        });
      },
    ];
  }

  /** The same for the procedures. Their tables are only of use together. */
  private proceduresOfSet({
    id,
    title,
    version,
  }: AeroSetInfo): [string, (signal: AbortSignal) => Promise<ProcedureSet>] {
    return [
      `${title}, procedures\n${id} ${version}`,
      async (signal) => {
        const { api } = this.parts;
        const [procedures, legs, lines] = await Promise.all([
          api.aeroTable(id, 'procedures', version, signal),
          api.aeroTable(id, 'procedure_legs', version, signal),
          api.aeroTable(id, 'procedure_lines', version, signal),
        ]);
        const table = new ProcedureTable(id, procedures, legs);
        return new ProcedureSet(table, new LineTable(id, lines, table.legCount));
      },
    ];
  }

  private readonly loadAirports = async (signal: AbortSignal): Promise<Airports> =>
    new Airports(await this.parts.api.aeroPlaces('airports', signal));

  private readonly loadRunways = async (signal: AbortSignal): Promise<Runways> =>
    new Runways(await this.parts.api.aeroPlaces('runways', signal));

  // ---------------------------------------------------------------- questions of the page

  get shownCount(): number {
    return this.shown.reduce((sum, set) => sum + set.shownCount, 0);
  }

  at(longitude: number, latitude: number): Airspace[] {
    const height = (metres: number | null): number => metres ?? Infinity;
    return this.shown
      .flatMap((set) => set.at(longitude, latitude))
      .map((airspace) => ({
        airspace,
        top: Math.max(...airspace.volumes.map(({ upper }) => height(upper.metres))),
        bottom: Math.max(...airspace.volumes.map(({ lower }) => lower.metres ?? 0)),
      }))
      .sort((a, b) => compare(b.top, a.top) || compare(b.bottom, a.bottom))
      .map(({ airspace }) => airspace);
  }

  async get(ref: AirspaceRef): Promise<Airspace | null> {
    const found = await this.locate(ref);
    return found && found.set.table.airspace(found.airspace);
  }

  private async locate(ref: AirspaceRef): Promise<{ set: AirspaceSet; airspace: number } | null> {
    const set = await this.loadFor(ref, (info) => this.airspacesOf(info));
    const airspace = set?.table.indexOf(ref) ?? -1;
    return set && airspace >= 0 ? { set, airspace } : null;
  }

  private async locateProcedure(ref: ProcedureRef): Promise<{ set: ProcedureSet; procedure: number } | null> {
    const set = await this.loadFor(ref, (info) => this.proceduresOfSet(info));
    const procedure = set?.table.indexOf(ref) ?? -1;
    return set && procedure >= 0 ? { set, procedure } : null;
  }

  /** Loads a part of the set that a reference names, also if it is not on the map. null: there is no such set. */
  private async loadFor<T>(
    ref: { set: string },
    partOf: (info: AeroSetInfo) => [string, (signal: AbortSignal) => Promise<T>],
  ): Promise<T | null> {
    await this.asked;
    const info = this.infoOf(ref.set);
    if (!info) return null;
    const [name, load] = partOf(info);
    this.pinned.add(name);
    return this.loads.load(name, load).finally(() => this.pinned.delete(name));
  }

  find(text: string, limit: number): ReturnType<AeroApi['find']> {
    const found = this.shown
      .flatMap((set) => set.find(text).map((match) => ({ ...match, set })))
      .sort((a, b) => a.quality - b.quality || a.name.length - b.name.length || compareNames(a.name, b.name));
    return {
      airspaces: found.slice(0, limit).map(({ set, airspace }) => set.table.airspace(airspace)),
      more: Math.max(0, found.length - limit),
    };
  }

  flyTo(ref: AirspaceRef): void {
    void this.locate(ref).then(
      (found) => {
        const box = found?.set.boxOf(found.airspace);
        if (box) this.parts.flyTo(box);
      },
      (error: unknown) => this.parts.onError(error),
    );
  }

  highlight(ref: AirspaceRef | null): void {
    if (equal(ref, this.highlighted)) return;
    this.highlighted = ref;
    this.emphasize();
  }

  // ---------------------------------------------------------------- procedures

  get shownProcedures(): number {
    return this.procedures.count;
  }

  get estimatesTurns(): boolean {
    return this.procedures.draws('turn');
  }

  get estimatesHolds(): boolean {
    return this.procedures.draws('hold');
  }

  proceduresOf(airport: string | null): Procedure[] {
    return this.procedures.of(airport);
  }

  procedureAirports(): ReturnType<AeroApi['procedureAirports']> {
    if (this.procedures.shown.length === 0) return [];
    const airports = this.airportList();
    return this.procedures.airports((code) => airports?.byCode(code)?.name ?? null);
  }

  procedureCounts(): ReturnType<AeroApi['procedureCounts']> {
    return this.procedures.counts();
  }

  async getProcedure(ref: ProcedureRef): Promise<Procedure | null> {
    const found = await this.locateProcedure(ref);
    return found && found.set.table.wholeProcedure(found.procedure);
  }

  findProcedures(text: string, limit: number): ReturnType<AeroApi['findProcedures']> {
    return this.procedures.find(text, limit);
  }

  flyToProcedure(ref: ProcedureRef): void {
    void this.locateProcedure(ref).then(
      (found) => {
        if (!found) return;
        const { set, procedure } = found;
        const box = set.boxOf(procedure);
        const airport = set.table.airports[procedure];
        if (box) this.parts.flyTo(box, set.placesOf(procedure));
        // One that is published in words only is flown near its airport all the same.
        else if (airport) this.flyToAirport(airport);
      },
      (error: unknown) => this.parts.onError(error),
    );
  }

  proceduresAt(x: number, y: number): Procedure[] {
    return this.scene ? this.procedures.at(x, y, this.parts.store.get().camera, this.scene) : [];
  }

  highlightProcedure(ref: ProcedureRef | null): void {
    if (equal(ref, this.highlightedProcedure)) return;
    this.highlightedProcedure = ref;
    this.emphasize();
  }

  // ---------------------------------------------------------------- airports

  /** Null until it is loaded, which the first call begins. */
  private airportList(): Airports | null {
    this.needsAirports = true;
    // Nobody is told of a change now: the page asks this while it draws itself.
    return this.airports ?? this.loads.get('airports', this.loadAirports);
  }

  findAirports(text: string, limit: number): AirportPlace[] {
    return this.airportList()?.find(text, limit) ?? [];
  }

  flyToAirport(code: string): void {
    this.needsAirports = true;
    void this.loads.load('airports', this.loadAirports).then(
      (airports) => {
        const place = airports.byCode(code);
        if (!place) return;
        this.flyAround(place);
      },
      () => undefined,
    );
  }

  private flyAround({ longitude, latitude }: { longitude: number; latitude: number }): void {
    const across = AIRPORT_BOX / Math.cos((latitude * Math.PI) / 180);
    this.parts.flyTo([
      longitude - across,
      latitude - AIRPORT_BOX,
      longitude + across,
      latitude + AIRPORT_BOX,
    ]);
  }

  // ---------------------------------------------------------------- points

  private get pointKinds(): readonly PointKind[] {
    return this.parts.store.get().aero.pointKinds ?? POINT_KINDS;
  }

  pointsAt(x: number, y: number): PointPlace[] {
    const { marks, scene } = this;
    if (!marks || !scene) return [];
    const screen = tiltedMap(this.parts.store.get().camera, scene.size, scene.altitudeScale);
    return this.points
      .flatMap((points) =>
        points
          .at(x, y, screen, marks.region.zoom, points.ofKinds(this.pointKinds))
          .map(({ row, distance }) => ({ distance, point: points.point(row) })),
      )
      .sort((a, b) => a.distance - b.distance)
      .map(({ point }) => point);
  }

  findPoints(text: string, limit: number): ReturnType<AeroApi['findPoints']> {
    const found = this.points
      .flatMap((points) => points.find(text).map(({ row, quality }) => ({ points, row, quality })))
      .sort((a, b) => a.quality - b.quality);
    return {
      points: found.slice(0, limit).map(({ points, row }) => points.point(row)),
      more: Math.max(0, found.length - limit),
    };
  }

  flyToPoint(point: PointPlace): void {
    this.flyAround(point);
  }

  get vfrReports(): AeroApi['vfrReports'] {
    if (!this.pointKinds.includes('vfr')) return [];
    return [true, false, null].filter((answer) => this.points.some(({ reports }) => reports.has(answer)));
  }

  counts(): ReturnType<AeroApi['counts']> {
    const choice = this.choice(this.parts.store.get().aero);
    const kinds = new Map<string, number>();
    const classes = new Map<string | null, number>();
    for (const { table } of this.shown) {
      countAirspaces(table, chosenVolumes(table, { ...choice, kinds: null }), table.kinds, kinds);
      countAirspaces(table, chosenVolumes(table, { ...choice, classes: null }), table.classes, classes);
    }
    return { kinds, classes };
  }

  async fetch(source: string, countries: string[]): Promise<void> {
    await this.parts.api.aeroFetch(source, countries);
  }

  async remove(set: string): Promise<void> {
    await this.parts.api.aeroRemove(set);
    await this.reload();
    // Without this, the page would say that it is missing. A new download switches itself on.
    const { store } = this.parts;
    const { aero } = store.get();
    if (this.missing.includes(set))
      store.set({ aero: { ...aero, sets: aero.sets.filter((id) => id !== set) } });
  }

  flyToSet(set: string): void {
    const box = this.infoOf(set)?.box;
    if (box) this.parts.flyTo(box);
  }

  issues(set: string): Promise<AeroIssue[]> {
    return this.parts.api.aeroIssues(set);
  }

  // ---------------------------------------------------------------- map

  /** Something may be on the map, now or at another zoom level. */
  get isShown(): boolean {
    const { shown, navaids, points, runways, emphases, procedures } = this;
    const lists = [shown, navaids, points, emphases, procedures.shown, procedures.emphases];
    return lists.some((list) => list.length > 0) || !!runways || this.showsAirports;
  }

  private get showsAirports(): boolean {
    return this.airports !== null && this.parts.store.get().aero.airports;
  }

  private chooseMarksSoon(): void {
    this.waiting ??= setTimeout(() => {
      this.waiting = this.marks = null;
      this.parts.redraw();
    }, NAMES_WAIT_MS);
  }

  /** The same objects as before if nothing has changed. */
  layers(scene: AeroScene): AeroLayers {
    this.scene = scene;
    if (!this.isShown) return NO_LAYERS;
    const { camera, aero } = this.parts.store.get();
    const { marks } = this;
    const isTilted = scene.altitudeScale > 0;
    if (marks?.style !== scene.style || !marks.region.fits(camera) || marks.altitudeScale > 0 !== isTilted) {
      this.marks = this.chooseMarks(camera, scene, aero);
      this.drawn = null;
    } else if (marks.altitudeScale !== scene.altitudeScale) this.chooseMarksSoon();
    const old = this.drawn?.scene;
    const isSame =
      old?.style === scene.style &&
      old.altitudeScale === scene.altitudeScale &&
      outlineLevel(old) === outlineLevel(scene) &&
      old.beforeId === scene.beforeId;
    if (!isSame) this.drawn = { scene, layers: this.draw(this.marks!, scene) };
    return this.drawn!.layers;
  }

  private chooseMarks(camera: Camera, { style, size, altitudeScale }: AeroScene, aero: AeroView): Marks {
    const region = new Region(camera);
    const board = new LabelBoard(
      altitudeScale > 0 ? tiltedMap(camera, size, altitudeScale) : flatMap(region.zoom),
    );
    const labels: Labels = { pieces: [], bars: [] };
    const symbols: PlacedSymbol[] = [];
    const add = (chosen: { symbols: PlacedSymbol[]; pieces: Labels['pieces'] }): void => {
      symbols.push(...chosen.symbols);
      labels.pieces.push(...chosen.pieces);
    };
    const addAirspaces = (set: AirspaceSet, rows: readonly number[], always: boolean): void => {
      const { pieces, bars } = airspaceLabels(set.table, set.index, rows, { style, region, board, always });
      labels.pieces.push(...pieces);
      labels.bars.push(...bars);
    };
    const chosen = this.emphases.filter(({ emphasis }) => emphasis !== 'highlighted');
    for (const { set, airspace } of chosen) addAirspaces(set, set.rowsOf(airspace), true);
    const fixes = this.procedures.selectedLabels({ style, region, board });
    // These wait until all are known, because a fix can lie on one of them.
    const points: typeof fixes = { symbols: [], pieces: [] };
    const navaids: typeof fixes = { symbols: [], pieces: [] };
    const keep = (all: typeof fixes, found: typeof fixes): void => {
      all.symbols.push(...found.symbols);
      all.pieces.push(...found.pieces);
    };
    if (this.showsAirports) add(this.airports!.choose(region, board, style));
    const runways = this.runways?.choose(region, board, style);
    labels.pieces.push(...(runways?.pieces ?? []));
    const addPoints = (isWanted: (kind: PointKind) => boolean): void => {
      const kinds = this.pointKinds.filter(isWanted);
      for (const places of this.points)
        keep(points, places.choose(region, board, style, places.ofKinds(kinds)));
    };
    // The routes between them have their names where there is still room: without the points nobody can fly them.
    addPoints((kind) => kind === 'vfr');
    if (aero.labels && region.zoom >= LABELS_FROM) {
      labels.pieces.push(...this.procedures.names({ style, region, board }));
      for (const set of this.shown) addAirspaces(set, set.labelRows(), false);
    }
    for (const places of this.navaids) keep(navaids, places.choose(region, board, style));
    addPoints((kind) => kind !== 'vfr');
    add(mergedPlaces(fixes, points, navaids));
    return { region, style, altitudeScale, labels, symbols, strips: runways?.strips ?? [] };
  }

  private draw({ labels, symbols, strips }: Marks, scene: AeroScene): AeroLayers {
    const { style, altitudeScale } = scene;
    const fills: Layer[] = [];
    const lines: Layer[] = [];
    if (strips.length > 0) fills.push(...runwayLayers(strips, scene));
    for (const set of this.shown) {
      const drawn = set.layers(scene);
      fills.push(...drawn.fills);
      lines.push(...drawn.lines);
    }
    for (const { set, airspace, emphasis } of this.emphases) {
      const drawn = set.emphasized(airspace, emphasis, scene);
      fills.push(...drawn.fills);
      lines.push(...drawn.lines);
    }
    lines.push(...this.procedures.layers(scene));
    if (symbols.length > 0) {
      if (this.sheet?.style !== style) this.sheet = { style, canvas: symbolSheet(...symbolColors(style)) };
      lines.push(symbolLayer(symbols, this.sheet.canvas, scene));
    }
    const hasLabels = labels.pieces.length > 0;
    return { fills, lines, labels: hasLabels ? labelLayers('aero-names', labels, style, altitudeScale) : [] };
  }

  /** The next picture gets new layers: the map was made anew and has thrown the old ones away. */
  forgetLayers(): void {
    this.drawn = null;
  }

  destroy(): void {
    this.destroyed = true;
    this.stopCamera();
    if (this.waiting !== null) clearTimeout(this.waiting);
    this.loads.keep(new Set());
    this.listeners.clear();
    this.shown = this.navaids = this.points = this.emphases = [];
    this.procedures.shown = this.procedures.emphases = [];
    this.airports = this.runways = null;
  }

  onChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  }
}

const boxOf = (sets: readonly AeroSetInfo[]): Box | null =>
  boxAround(sets.flatMap(({ box }) => (box ? [box] : [])));

/** With what a new set has, and with its kinds and classes if nothing of them would be on the map otherwise. */
export function withSet(view: AeroView, set: AeroSetInfo): AeroView {
  const { counts, kinds, classes } = set;
  const chosen = view.kinds ?? DEFAULT_KINDS;
  const isKind = kinds.length === 0 || kinds.some(({ kind }) => chosen.includes(kind));
  const isClass = !view.classes || classes.some(({ icaoClass }) => view.classes!.includes(icaoClass));
  const hasLines = counts.airspaces + counts.procedures > 0;
  const showsPoints = counts.points > 0 && (set.added || !hasLines);
  const pointKinds = set.pointKinds.map(({ kind }) => kind);
  const isPointKind = !view.pointKinds || pointKinds.some((kind) => view.pointKinds!.includes(kind));
  return {
    ...view,
    airspaces: view.airspaces || counts.airspaces > 0,
    kinds: isKind ? view.kinds : [...chosen, ...kinds.map(({ kind }) => kind)],
    classes: isClass ? view.classes : null,
    points: view.points || showsPoints,
    pointKinds: showsPoints && !isPointKind ? [...view.pointKinds!, ...pointKinds] : view.pointKinds,
    ...withProcedures(view, set),
  };
}

function withProcedures(view: AeroView, { procedures, added }: AeroSetInfo): Partial<AeroView> {
  if (procedures.length === 0) return {};
  const chosen = view.procedureKinds ?? DEFAULT_PROCEDURE_KINDS;
  const kinds = procedures.filter(({ drawn }) => drawn > 0).map(({ kind }) => kind);
  const isKind = kinds.length === 0 || kinds.some((kind) => chosen.includes(kind));
  return {
    procedures: true,
    procedureKinds: isKind ? view.procedureKinds : [...chosen, ...kinds],
    // Which airports a file has is not known yet, and an own one shall be seen.
    ...(added && { procedureAirports: null, procedureRunways: null }),
  };
}

const { compare: compareNames } = new Intl.Collator('en', { numeric: true });

/** Source and country of a set, without the date. */
const origin = (id: string): string => id.slice(0, id.lastIndexOf('/'));

const compare = (a: number, b: number): number => (a === b ? 0 : a - b);
