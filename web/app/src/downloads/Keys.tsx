import { useId, useRef, useState } from 'react';
import type { RecordingSource, SourceKey, SourcesAnswer } from '@visualizair/sdk';
import { useServices } from '../hooks';
import { keyCommand, keysWord, missingKeys } from './request';
import { Command, Outside } from './Text';

interface KeysProps {
  source: RecordingSource;
  answer: SourcesAnswer;
  refresh: () => Promise<void>;
  onSaved: () => void;
  /** Somebody has tried to download without them. */
  wanted: boolean;
}

/**
 * The keys that a source needs: where they are, and fields for new ones. What is typed stays in the fields. It goes to the
 * server and nowhere else, not even into the state of the page.
 */
export function Keys({ source, answer, refresh, onSaved, wanted }: KeysProps) {
  const { sources } = useServices();
  const id = useId();
  const fields = useRef<HTMLDivElement>(null);
  const [changes, setChanges] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const missing = missingKeys(source);
  // What the environment says goes first, so a key in the file would change nothing.
  const own = source.keys.filter(({ state }) => state !== 'environment');
  const asked = changes ? own : missing;
  const isSet = missing.length === 0;
  const [word, them] = source.keys.length > 1 ? ['keys', 'them'] : ['key', 'it'];

  const send = async (keys: Record<string, string | null>) => {
    setBusy(true);
    setProblem(null);
    try {
      await sources.saveKeys(keys);
      setChanges(false);
      for (const input of fields.current?.querySelectorAll('input') ?? []) input.value = '';
      onSaved();
      await refresh();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    }
    setBusy(false);
  };
  const save = () => {
    const inputs = [...fields.current!.querySelectorAll('input')];
    const empty = inputs.find((input) => input.value.trim() === '');
    if (empty) {
      setProblem(`Fill in “${asked.find(({ variable }) => variable === empty.name)!.title}”.`);
      return empty.focus();
    }
    void send(Object.fromEntries(inputs.map((input) => [input.name, input.value.trim()])));
  };
  return (
    <section className={isSet ? 'keys' : 'keys missing'} aria-labelledby={`${id}title`}>
      <h3 id={`${id}title`}>
        {isSet ? 'Your' : 'This source needs your own'} {word}
      </h3>
      {source.keys
        .filter((key) => key.state !== null && !asked.includes(key))
        .map((key) => (
          <div key={key.variable} className="line">
            <span>{key.title}</span>
            <span>
              {key.state === 'file' ? (
                'Key saved on this computer'
              ) : (
                <>
                  From the environment variable <code>{key.variable}</code>
                </>
              )}
            </span>
          </div>
        ))}
      {!isSet && (
        <p>
          {source.keysUrl ? (
            <>
              You get {them} at{' '}
              <Outside href={source.keysUrl}>{source.keysUrl.replace(/^https:\/\//, '')}</Outside>.{' '}
            </>
          ) : (
            <>
              You get {them} from the people behind the source:{' '}
              <Outside href={source.url}>{source.url}</Outside>.{' '}
            </>
          )}
          Without {them}, nothing can be downloaded here.
        </p>
      )}
      {asked.length > 0 &&
        (answer.keysHere ? (
          <div
            ref={fields}
            className="key-fields"
            onKeyDown={(event) => {
              // Inside of the other form. Enter means this one here.
              if (event.key !== 'Enter' || !(event.target instanceof HTMLInputElement)) return;
              event.preventDefault();
              save();
            }}
          >
            {asked.map((key) => (
              <KeyField key={key.variable} sourceKey={key} />
            ))}
            <div className="key-actions">
              <button type="button" disabled={busy} onClick={save}>
                {asked.length === 1 ? 'Save key' : 'Save keys'}
              </button>
              {changes && (
                <button type="button" className="quiet" onClick={() => setChanges(false)}>
                  Keep the old
                </button>
              )}
            </div>
            <p className="hint">
              {asked.length === 1 ? 'It is' : 'They are'} kept in a private file on this computer, and only
              sent to the source itself: {source.hosts.join(', ')}.
            </p>
          </div>
        ) : (
          <>
            <p>
              This page does not take keys, because the server runs in a container or can be reached by other
              computers. Type this in a terminal on the computer of the server:
            </p>
            <Command text={keyCommand(answer.keyCommand, source)} />
            <div className="key-actions">
              <button type="button" onClick={() => void refresh()}>
                Look again
              </button>
            </div>
          </>
        ))}
      {isSet && !changes && answer.keysHere && own.length > 0 && (
        <div className="key-actions">
          <button type="button" className="quiet" onClick={() => setChanges(true)}>
            Change…
          </button>
          <button
            type="button"
            className="quiet"
            disabled={busy}
            onClick={() => void send(Object.fromEntries(own.map(({ variable }) => [variable, null])))}
          >
            Forget {own.length > 1 && keysWord(own.length)}
          </button>
        </div>
      )}
      {(problem ?? answer.keysProblem) && (
        <p className="mistake" role="alert">
          {problem ?? answer.keysProblem}
        </p>
      )}
      {wanted && !isSet && !problem && (
        <p className="mistake" role="alert">
          Save {keysWord(source.keys.length)} first.
        </p>
      )}
    </section>
  );
}

function KeyField({ sourceKey }: { sourceKey: SourceKey }) {
  const id = useId();
  const { variable, title, hint, secret } = sourceKey;
  return (
    <div className="line">
      <label htmlFor={id}>{title}</label>
      <input
        id={id}
        name={variable}
        type={secret ? 'password' : 'text'}
        autoComplete="off"
        spellCheck={false}
        maxLength={4096}
        aria-describedby={hint ? `${id}hint` : undefined}
      />
      {hint && (
        <p id={`${id}hint`} className="hint">
          {hint}
        </p>
      )}
    </div>
  );
}
