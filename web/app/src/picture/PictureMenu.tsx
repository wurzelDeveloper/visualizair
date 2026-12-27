import { legend, type OpenDataset, type ViewerApi } from '@visualizair/sdk';
import { categoryLabel, columnLabel, count } from '../format';
import { chips } from '../filters/filterState';
import { useSetting, useViewer } from '../hooks';
import { sourceText } from '../status/Attribution';
import { clock, dateTime, dayName, duration, startOfDay } from '../time';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { type Caption, withCaption } from './picture';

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
  const save = async () => {
    try {
      const map = await viewer.screenshot();
      download(explained ? await explain(map, current, viewer) : map, fileName(current, viewer));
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
          <p className="hint">PNG with twice the pixels of the screen.</p>
          <button
            type="button"
            onClick={() => {
              close();
              void save();
            }}
          >
            Save
          </button>
        </>
      )}
    </Popover>
  );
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
  const { timeWindow, cursor, filter, altitude, style: overrides } = viewer.store.get();
  const model = viewer.style && legend(viewer.style[viewer.mode], overrides, flights, viewer.shown);
  return {
    title: detail.title,
    period:
      cursor === null
        ? periodText(...timeWindow)
        : `${dayName(cursor, true)} ${clock(cursor)} UTC, with the ${duration(viewer.playback.trail)} before`,
    flights: `${count(viewer.onMap)} of ${count(flights.length)} flights`,
    filters: chips(filter, altitude, flights)
      .map((chip) => chip.text)
      .join('   ·   '),
    legend: model && {
      ...model,
      title: model.by !== null && flights.column(model.by) ? columnLabel(model.by) : model.title,
      entries: model.entries.map((entry) => ({
        ...entry,
        label: model.by === null ? entry.label : categoryLabel(model.by, entry.label),
      })),
    },
    source: `${sourceText(detail, viewer.foreignMap)}. Made with visualizAIR.`,
  };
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

function download(picture: Blob, name: string): void {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(picture);
  link.download = name;
  link.click();
  // The download reads the address only after this function has ended.
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
