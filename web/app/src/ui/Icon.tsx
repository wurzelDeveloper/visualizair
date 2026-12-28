/** Line icons on a grid of 16, drawn for this page. */
const PATHS = {
  play: 'M5 3.2v9.6L12.6 8z',
  pause: 'M5.5 3.5v9M10.5 3.5v9',
  stop: 'M4 4h8v8H4z',
  panel: 'M2.5 3.5h11v9h-11zM6.5 3.5v9',
  camera: 'M2.5 5h2.7l1-1.5h3.6l1 1.5h2.7v7.5h-11zM8 6.6a2 2 0 1 0 0 4 2 2 0 0 0 0-4z',
  bookmark: 'M4.5 2.8h7v10.4L8 10.4l-3.5 2.8z',
  close: 'M4 4l8 8M12 4l-8 8',
  down: 'M4.5 6.5L8 10l3.5-3.5',
  up: 'M4.5 9.5L8 6l3.5 3.5',
  left: 'M9.8 4.2L6 8l3.8 3.8',
  right: 'M6.2 4.2L10 8l-3.8 3.8',
  polygon: 'M3 5.5L9 3l4.5 4.5-3 5.5-6-1z',
  copy: 'M6 5.8h7v7.4H6zM3 10.2V2.8h7',
  target: 'M8 4.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6zM8 1.8v3M8 11.2v3M1.8 8h3M11.2 8h3',
  trash: 'M3.5 4.5h9M6.5 4.5v-1.7h3v1.7M4.8 4.5l.6 8.7h5.2l.6-8.7',
  fit: 'M2.8 6V2.8H6M10 2.8h3.2V6M13.2 10v3.2H10M6 13.2H2.8V10',
  columns: 'M2.5 3.5h11v9h-11zM6.2 3.5v9M9.8 3.5v9',
  sun: 'M8 5.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6zM8 1.6v1.6M8 12.8v1.6M1.6 8h1.6M12.8 8h1.6M3.5 3.5l1.1 1.1M11.4 11.4l1.1 1.1M12.5 3.5l-1.1 1.1M4.6 11.4l-1.1 1.1',
  help: 'M5.9 6.1a2.2 2.2 0 1 1 3.2 2c-.8.4-1.1.8-1.1 1.6M8 12v.1',
  warning: 'M8 2.6l6 10.8H2zM8 6.6v3.2M8 11.6v.1',
  check: 'M3.5 8.4l3 3 6-6.6',
  eye: 'M1.8 8S4 3.8 8 3.8 14.2 8 14.2 8 12 12.2 8 12.2 1.8 8 1.8 8zM8 6.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z',
  eyeOff:
    'M3.4 5.6C2.4 6.7 1.8 8 1.8 8S4 12.2 8 12.2c.9 0 1.7-.2 2.4-.5M6.2 4c.6-.1 1.2-.2 1.8-.2 4 0 6.2 4.2 6.2 4.2s-.6 1.2-1.7 2.3M2.8 2.8l10.4 10.4',
  plus: 'M8 3.5v9M3.5 8h9',
  download: 'M8 2.8v7M5 7l3 3 3-3M3 13.2h10',
  large: 'M9.5 2.8h3.7v3.7M13.2 2.8L9 7M6.5 13.2H2.8V9.5M2.8 13.2L7 9',
  folder: 'M2 4.2h4l1.2 1.6H14v7H2z',
  file: 'M4 2.5h5l3 3v8H4zM9 2.5v3h3',
  clock: 'M8 2.6a5.4 5.4 0 1 0 0 10.8A5.4 5.4 0 0 0 8 2.6zM8 5v3.2l2.2 1.4',
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg
      className="icon"
      viewBox="0 0 16 16"
      width="16"
      height="16"
      aria-hidden="true"
      fill={name === 'play' ? 'currentColor' : 'none'}
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
