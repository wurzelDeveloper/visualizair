import { legend, type AeroSetInfo, type OpenDataset, type ViewerApi } from '@visualizair/sdk';
import { shownGroups, shownProcedureKinds } from '../airspace/AirspaceLegend';
import { choiceText, HOLD_LEGEND, TURN_LEGEND } from '../airspace/procedures';
import {
  aeroSourceText,
  dateWarning,
  hasAirspaces,
  licenceWarning,
  shownSets,
  withProcedures,
} from '../airspace/sets';
import { useAero } from '../airspace/useAero';
import { useAnalyses, useCanRun } from '../analyses/hooks';
import { trackColours } from '../analyses/legends';
import { categoryLabel, columnLabel, count } from '../format';
import { chips } from '../filters/filterState';
import { useSetting, useStateKey, useViewer } from '../hooks';
import { sourceText } from '../status/Attribution';
import { clock, dateTime, dayName, duration, startOfDay } from '../time';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { type Caption, type CaptionLegend, type LineLook, withCaption } from './picture';
import { outdated, resultCaptions } from './resultCaptions';
import { save } from './save';

/** Saves the map as PNG, with or without what one needs to understand it later. */
export function PictureMenu({
  current,
  onNotice,
}: {
  current: OpenDataset;
  onNotice: (text: string) => void;
}) {
  const viewer = useViewer();
  const [explained, setExplained] = useSetting('pictureWithLegend', true);
  const make = async () => {
    try {
      const map = await viewer.screenshot();
      save(explained ? await explain(map, current, viewer) : map, fileName(current, viewer));
    } catch (error) {
      onNotice(`The picture could not be made. ${error instanceof Error ? error.message : ''}`);
    }
  };
  return (
    <Popover
      label="Save the map as a picture"
      button={<Icon name="camera" />}
      buttonClass="icon-button"
      align="end"
      className="picture-menu"
    >
      {(close) => (
        <>
          <h3>Picture of the map</h3>
          <label className="check">
            <input
              type="checkbox"
              checked={explained}
              onChange={(event) => setExplained(event.target.checked)}
            />
            With legend, period and source
          </label>
          <Outdated />
          <Licences />
          <p className="hint">PNG with twice the pixels of the screen.</p>
          <button
            type="button"
            onClick={() => {
              close();
              void make();
            }}
          >
            Save
          </button>
        </>
      )}
    </Popover>
  );
}

/** The picture would show a result beside filters that it was not calculated with. */
function Outdated() {
  const { analyses } = useViewer();
  const results = outdated(useAnalyses());
  const canRun = useCanRun();
  return results.map((shown) => (
    <div key={shown.analysis} className="stale" role="status">
      <Icon name="warning" />
      <span>
        {shown.title}: filters or plugin have changed. The picture will say what it was calculated from.
      </span>
      {canRun(shown) && (
        <button type="button" disabled={shown.job !== null} onClick={() => analyses.again(shown.analysis)}>
          {shown.job ? 'Calculating…' : 'Run again'}
        </button>
      )}
    </div>
  ));
}

/** For whoever saves the picture. The picture itself only names the source. */
function Licences() {
  const { answer } = useAero();
  const view = useStateKey('aero');
  if (!view.airspaces && !view.procedures) return null;
  return shownSets(answer, view).map((set) => {
    const text = licenceWarning(set);
    return (
      text && (
        <p key={set.id} className="set-warning">
          <Icon name="warning" />
          <span>
            {set.title}: {text}
          </span>
        </p>
      )
    );
  });
}

function explain(map: Blob, current: OpenDataset, viewer: ViewerApi): Promise<Blob> {
  const style = getComputedStyle(document.documentElement);
  const color = (name: string) => style.getPropertyValue(`--vz-${name}`).trim();
  return withCaption(
    map,
    document.querySelector('.map')!.clientWidth,
    captionOf(current, viewer),
    { background: color('panel'), text: color('text'), muted: color('text-muted'), line: color('border') },
    getComputedStyle(document.body).fontFamily,
  );
}

function captionOf(current: OpenDataset, viewer: ViewerApi): Caption {
  const { detail, flights } = current;
  const state = viewer.store.get();
  const { timeWindow, cursor, style: overrides, showTracks, aero } = state;
  // Colours of a result are explained with that result.
  const isOwn = trackColours(viewer.analyses.list) === null;
  const model =
    showTracks &&
    isOwn &&
    viewer.style &&
    legend(viewer.style[viewer.mode], overrides, flights, viewer.shown);
  return {
    title: detail.title,
    period:
      cursor === null
        ? periodText(...timeWindow)
        : `${dayName(cursor, true)} ${clock(cursor)} UTC, with the ${duration(viewer.playback.trail)} before`,
    flights: `${count(viewer.onMap)} of ${count(flights.length)} flights`,
    filters: chips(state, current, viewer.attributes)
      .map((chip) => chip.text)
      .join('   ·   '),
    legends: [
      ...resultCaptions(viewer.analyses.list, viewer.plugins.list, current, viewer.attributes),
      ...aeroCaptions(viewer),
      ...(model
        ? [
            {
              ...model,
              title: model.by !== null && flights.column(model.by) ? columnLabel(model.by) : model.title,
              entries: model.entries.map((entry) => ({
                ...entry,
                label: model.by === null ? entry.label : categoryLabel(model.by, entry.label),
              })),
            },
          ]
        : []),
    ],
    source: `${sourceText(detail, aeroSourceText(viewer.aero.answer, aero, true), viewer.foreignMap)}. Made with visualizAIR.`,
  };
}

/** The colours of the procedures and airspaces, and of which date these are if that is far from the recording. */
function aeroCaptions({ aero, store, style, mode, current }: ViewerApi): CaptionLegend[] {
  const view = store.get().aero;
  const { procedures, airspaces } = style?.[mode] ?? {};
  const caption = (
    title: string,
    sets: AeroSetInfo[],
    entries: { name: string; color?: string; look?: LineLook }[],
    choice = '',
  ): CaptionLegend => ({
    ...{ title, unit: '', ramp: null, missing: null, rules: [] },
    note: [
      choice,
      ...sets.map((set) => {
        const text = dateWarning(set, current!.detail);
        return text && `${set.title}: ${text}`;
      }),
    ]
      .filter(Boolean)
      .join(' '),
    entries: entries.map(({ name, color, look }) => ({
      ...{ label: name, color: color ?? null, count: null, hidden: false, look },
    })),
  });
  const kinds = shownProcedureKinds(aero.answer, view).map(({ kind, name }) => ({
    ...{ name, color: procedures?.kinds[kind], look: kind === 'vfr_route' ? ('dashed' as const) : undefined },
  }));
  const estimates = [
    ...(aero.estimatesTurns ? [{ name: TURN_LEGEND, look: 'turn' as const }] : []),
    ...(aero.estimatesHolds ? [{ name: HOLD_LEGEND, look: 'hold' as const }] : []),
  ];
  const groups = shownGroups(aero.answer, view).map(({ group, name }) => ({
    ...{ name, color: airspaces?.groups[group] },
  }));
  const shown = shownSets(aero.answer, view);
  // The date of a set with both is told once.
  const ofProcedures = shown.filter(
    (set) => kinds.length > 0 && withProcedures(set) && !(groups.length > 0 && hasAirspaces(set)),
  );
  const others = shown.filter((set) => !ofProcedures.includes(set));
  return [
    ...(kinds.length > 0
      ? [caption('Procedures', ofProcedures, [...kinds, ...estimates], choiceText(view))]
      : []),
    ...(groups.length > 0 ? [caption('Airspaces', others, groups)] : []),
  ];
}

/** "Fri 18 Sep 2026 06:00:00 to 12:00:00 UTC" */
function periodText(from: number, to: number): string {
  const sameDay = startOfDay(from) === startOfDay(to);
  return `${dayName(from, true)} ${clock(from)} to ${sameDay ? '' : `${dayName(to, true)} `}${clock(to)} UTC`;
}

/** "germany-day 2026-09-18 0600.png": pictures of several times lie side by side. */
function fileName({ detail }: OpenDataset, viewer: ViewerApi): string {
  const { cursor, timeWindow } = viewer.store.get();
  return `${detail.id} ${dateTime(cursor ?? timeWindow[0])
    .slice(0, 16)
    .replace(':', '')}.png`;
}
