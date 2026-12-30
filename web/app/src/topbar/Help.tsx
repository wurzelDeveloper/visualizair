import { useEffect, useRef } from 'react';
import type { ViewerApi } from '@visualizair/sdk';
import { IconButton } from '../ui/controls';

type Line = [what: string, text: string];

const PLAY: Line[] = [
  ['Space', 'Play or pause'],
  ['[ and ]', 'Time window or playback earlier and later'],
  ['/', 'Search flights'],
];
const WHOLE: Line = ['F', 'Show the whole area'];
const FLIGHT: Line = ['G', 'Go to the selected flight'];
const VIEW: Line = ['2 and 3', 'Flat map or 3D'];
const LABELS: Line = ['L', 'Label the selected flight. Once more, back to where you were'];
const TRACKS: Line = ['T', 'Hide or show the tracks'];
const MIDDLE: Line = ['A', 'What airspaces are in the middle of the map'];
const PANELS: Line = ['H', 'Hide or show all panels'];
const HELP: Line = ['?', 'This help'];

const KEYS: Line[] = [
  ...[...PLAY, WHOLE, FLIGHT, LABELS, VIEW, TRACKS, MIDDLE, PANELS],
  ['Esc', 'Clear the selection, or cancel drawing'],
  HELP,
];
const KEYS_ALONE: Line[] = [
  ...[WHOLE, VIEW, MIDDLE, PANELS],
  ['Esc', 'Close what the map says about a place'],
  HELP,
];

const TILT: Line = ['Right-drag the map in 3D', 'Tilt and turn. Or hold Ctrl and drag'];
const POINTER: Line[] = [
  ['Click a track', 'Select the flight. With Shift, Ctrl or on a Mac Cmd, several'],
  ['Drag on the timeline', 'New time window, or move the one there. In playback, another moment'],
  ['Wheel on the timeline', 'Zoom in time. With Shift, move along'],
  ['Double-click the timeline', 'Whole recording'],
  TILT,
  ['Click a flight in the list', 'Select. A double click also goes there'],
  [
    'Right-click the map',
    'What procedures and airspaces are there. Beside the tracks, a normal click does it, too',
  ],
  ['Click an airport of a result', 'Show only its flights. Once more, all again'],
];
const POINTER_ALONE: Line[] = [['Click the map', 'What procedures and airspaces are there'], TILT];

/** Where the recordings are, for those who look here for what no key does. */
function recordingLines({ canImport, canDownload }: Pick<HelpProps, 'canImport' | 'canDownload'>): Line[] {
  const ways = [
    'Open another one',
    canImport && 'import your files',
    canDownload && 'download flights from a source',
  ].filter((way) => way !== false);
  const lines: Line[] = [['Name of the recording, at the top', ways.join(', or ')]];
  if (canDownload)
    lines.push([
      'Source, at the lower edge of the map',
      'Licence of the data. For a download also when it was made, with which choices, and what was missing',
    ]);
  return lines;
}

interface HelpProps {
  canImport: boolean;
  canDownload: boolean;
  /** Without flights, what is for them does nothing and is not here. */
  place: ViewerApi['place'];
  open: boolean;
  onClose: () => void;
}

export function Help({ place, canImport, canDownload, open, onClose }: HelpProps) {
  const isAlone = place === 'airspace';
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open) dialog.current!.showModal();
    else dialog.current!.close();
  }, [open]);
  return (
    <dialog
      ref={dialog}
      className="dialog help"
      aria-labelledby="help-title"
      onClose={onClose}
      onClick={(event) => {
        // Only the backdrop belongs to the dialog itself; its content fills the rest.
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div>
        <header>
          <h2 id="help-title">Help</h2>
          <IconButton icon="close" label="Close" onClick={onClose} />
        </header>
        <h3>Keys</h3>
        <dl>
          {(isAlone ? KEYS_ALONE : KEYS).map(([key, text]) => (
            <div key={key}>
              <dt>
                {key.split(' and ').map((part, i) => (
                  <span key={part}>
                    {i > 0 && ' and '}
                    <kbd>{part}</kbd>
                  </span>
                ))}
              </dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        <h3>Mouse</h3>
        <dl>
          {(isAlone ? POINTER_ALONE : POINTER).map(([action, text]) => (
            <div key={action}>
              <dt>{action}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        <h3>Recordings</h3>
        <dl>
          {recordingLines({ canImport, canDownload }).map(([where, text]) => (
            <div key={where}>
              <dt>{where}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        <p className="hint">
          {!isAlone &&
            'All times are UTC, unless weekday and time are set for another zone. Altitudes are pressure altitudes. '}
          The look of {isAlone ? 'airspaces' : 'tracks'} and page can be changed in a style file: start with{' '}
          <code>visualizair serve --style FILE</code>.{' '}
          <a href="/THIRD-PARTY-NOTICES.txt" target="_blank" rel="noreferrer">
            Licences of the programs, fonts and maps in this page
          </a>
        </p>
      </div>
    </dialog>
  );
}
