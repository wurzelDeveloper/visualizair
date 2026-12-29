import type { AnalysisResult } from '@visualizair/sdk';
import { useCurrent, useServices } from '../hooks';
import { save } from '../picture/save';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { noteFile, noteText } from './sourceNote';

/** Characters that some system does not allow in the name of a file. */
const fileName = (name: string) => name.replace(/[\\/:*?"<>|]+/g, ' ').trim();

/** `note`: source and licence, which stand below the chart in the file. */
export type Picture = (format: 'svg' | 'png', note: string) => Promise<Blob>;

export function ChartActions({ picture, name }: { picture: Picture; name: string }) {
  const current = useCurrent();
  return (
    <SaveMenu label="Save the chart">
      {(close) =>
        (['svg', 'png'] as const).map((format) => (
          <li key={format}>
            <button
              type="button"
              onClick={() => {
                close();
                void picture(format, noteText(current!.detail)).then((file) =>
                  save(file, `${fileName(name)}.${format}`),
                );
              }}
            >
              {format === 'svg' ? 'SVG, for papers' : 'PNG, large'}
            </button>
          </li>
        ))
      }
    </SaveMenu>
  );
}

/** The whole table, also if the page shows only a part of it. */
export function TableExport({ result, table }: { result: AnalysisResult; table: string }) {
  const { downloads } = useServices();
  const current = useCurrent();
  const name = fileName(`${result.info.title} ${table}`);
  return (
    <SaveMenu label={`Save the table ${table}`}>
      {(close) => (
        <>
          {(['csv', 'parquet'] as const).map((format) => (
            <li key={format}>
              <a
                href={downloads.table(result.info.id, table, format)}
                download={`${name}.${format}`}
                onClick={close}
              >
                {format === 'csv' ? 'CSV' : 'Parquet'}
              </a>
            </li>
          ))}
          <li>
            <button
              type="button"
              onClick={() => {
                close();
                const text = noteFile(result.info, table, current!.detail);
                save(new Blob([text], { type: 'text/plain' }), `${name} source.txt`);
              }}
            >
              Source and licence, as text
            </button>
          </li>
        </>
      )}
    </SaveMenu>
  );
}

function SaveMenu({ label, children }: { label: string; children: (close: () => void) => React.ReactNode }) {
  return (
    <Popover
      label={label}
      button={<Icon name="download" />}
      buttonClass="icon-button"
      align="end"
      className="menu"
    >
      {(close) => <ul>{children(close)}</ul>}
    </Popover>
  );
}
