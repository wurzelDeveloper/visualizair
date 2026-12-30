import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import {
  ApiError,
  isAbort,
  type EstimateRequest,
  type RecordingSource,
  type SourceEstimate,
  type SourcesAnswer,
} from '@visualizair/sdk';
import { FieldRow, MoreOptions, reveal } from '../analyses/ParamForm';
import { Traceback } from '../analyses/ResultCard';
import { draftOf, fieldsOf, readDraft, type Draft, type Field, type Reading } from '../analyses/schema';
import { useServices } from '../hooks';
import { AreaField } from '../imports/AreaField';
import { areaMistake, nameMistake } from '../imports/request';
import { Keys } from './Keys';
import { areaOfView, inWords, missingKeys, proposedName, sourceArea } from './request';
import { Outside, Text } from './Text';
import type { DownloadProcess } from './useDownload';

interface DownloadFormProps {
  answer: SourcesAnswer;
  refresh: () => Promise<void>;
  process: DownloadProcess;
  /** Names that are taken. */
  datasets: string[];
}

const NOT_HERE = 'the terminal can set it: visualizair download SOURCE --set NAME=VALUE';

/** From whom, what of it, and what it costs. */
export function DownloadForm({ answer, refresh, process, datasets }: DownloadFormProps) {
  const { viewer } = useServices();
  const { state, choose } = process;
  const { choices, busy, mistake, taken, note } = state;
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  const [tried, setTried] = useState(false);
  const [left, setLeft] = useState<ReadonlySet<string>>(new Set());
  const source = answer.sources.find((entry) => entry.id === choices.source) ?? answer.sources[0]!;

  const fields = useMemo(() => fieldsOf(source.schema), [source.schema]);
  const values = choices.values[source.id] ?? {};
  const draft = (field: Field): Draft => values[field.name] ?? draftOf(field, field.initial);
  const readings = fields.map((field) => ({ field, reading: readDraft(field, draft(field)) }));
  const takesArea = source.area !== 'none';
  const area = takesArea ? sourceArea(choices.area) : null;
  const wrongArea = takesArea ? areaMistake(choices.area) : null;
  const noArea = source.area === 'required' && area === null;
  const request = useMemo((): EstimateRequest | null => {
    if (readings.some(({ reading }) => 'mistake' in reading) || wrongArea || noArea) return null;
    const options = readings.flatMap(({ field, reading }) =>
      // What cannot be set here keeps the default of the plugin.
      field.kind === 'unsupported' || 'mistake' in reading ? [] : [[field.name, reading.value] as const],
    );
    return { options: Object.fromEntries(options), area };
    // All of these come from the choices.
  }, [source, choices.values, choices.area]);
  const { estimate, refusal, last, wantsArea } = useEstimate(source.id, request);
  /** With an airport, for example, a source can do without the area that it needs otherwise. */
  const areaHint =
    source.area === 'required'
      ? 'This source needs an area.'
      : area !== null
        ? ''
        : wantsArea
          ? 'Needed with these choices.'
          : 'May stay empty.';

  /** The last proposal stays until there is another one, so that the field does not flicker. */
  const lastName = useRef('');
  if (estimate) lastName.current = proposedName(estimate.name, datasets);
  const name = choices.name ?? lastName.current;
  const isListed = datasets.includes(name);
  const exists = isListed || (taken !== null && name === taken);
  const wrongName =
    (choices.name === null ? null : nameMistake(name)) ??
    (isListed && !choices.overwrite ? 'There is a recording with this name already.' : null);
  const lacksKey = missingKeys(source).length > 0;
  /** What the source says about one choice: at the last attempt, or now. */
  const refused = mistake?.field ? mistake : tried ? refusal : null;
  const fieldNamed = (name: string | null) => fields.find((field) => field.name === name);
  const refusedAt = (name: string) =>
    refused?.field === name ? inWords(refused.message, fieldNamed(name), true) : null;
  const areaProblem =
    refusedAt('area') ?? (tried ? (wrongArea ?? (noArea ? 'This source needs an area.' : null)) : null);
  const nameProblem = refusedAt('name') ?? (tried ? wrongName : null);
  const termsProblem = tried && source.terms && !choices.agreed ? 'Agree to the terms first.' : null;
  const isShownAtField =
    refused !== null &&
    refused.field !== null &&
    [...fields.map((field) => field.name), 'area', 'name', 'terms'].includes(refused.field);
  /** The mistake of a field, once somebody has left it or tried to start. */
  const mistakeAt = ({ name }: Field, reading: Reading) =>
    refusedAt(name) ?? ((tried || left.has(name)) && 'mistake' in reading ? reading.mistake : null);
  /** Why there is no estimate, unless it already stands at its field. */
  const unknown = (() => {
    for (const { field, reading } of readings)
      if ('mistake' in reading)
        return mistakeAt(field, reading) === null ? `${field.label}: ${reading.mistake}` : null;
    if (areaProblem) return null;
    return wrongArea ?? (noArea ? 'Choose an area to see what the download needs.' : null);
  })();

  const start = () => {
    flushSync(() => setTried(true));
    const isWrong =
      request === null ||
      wrongName !== null ||
      lacksKey ||
      (source.terms && !choices.agreed) ||
      refusal !== null;
    if (isWrong) return focusMistake(form.current!);
    const known = { name: choices.name ?? (estimate ? name : null), overwrite: exists && choices.overwrite };
    void process.begin(source.id, request, { ...known, known: datasets });
  };
  // What the server has refused is only known now.
  useEffect(() => {
    if (mistake?.field) focusMistake(form.current!);
  }, [mistake]);

  const row = ({ field, reading }: (typeof readings)[number]) => (
    <div
      key={`${source.id} ${field.name}`}
      data-wrong={refusedAt(field.name) !== null || (tried && 'mistake' in reading) || undefined}
    >
      <FieldRow
        field={field}
        draft={draft(field)}
        elsewhere={NOT_HERE}
        mistake={mistakeAt(field, reading)}
        onChange={(next) =>
          choose({ values: { ...choices.values, [source.id]: { ...values, [field.name]: next } } })
        }
        onLeave={() => setLeft(new Set([...left, field.name]))}
      />
    </div>
  );
  return (
    <form
      ref={form}
      className="import-form download-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        start();
      }}
    >
      {!answer.enabled && (
        <p className="why-not" role="note">
          {answer.reason ?? 'This server cannot download recordings.'}
        </p>
      )}
      <div className="scroll">
        <fieldset disabled={!answer.enabled}>
          <SourceChoice
            sources={answer.sources}
            chosen={source}
            onChoose={(next) => {
              setTried(false);
              setLeft(new Set());
              lastName.current = '';
              choose({ source: next, agreed: false });
            }}
          />
          {source.keys.length > 0 && (
            <Keys
              key={source.id}
              {...{ source, answer, refresh }}
              // What was wrong at the last attempt may have been the key.
              onSaved={() => choose({})}
              wanted={tried}
            />
          )}
          <section aria-label="What to download">
            <h3>What to download</h3>
            <div className="param-form">{readings.filter(({ field }) => !field.advanced).map(row)}</div>
            {takesArea && (
              <div className="area-choice" data-wrong={areaProblem !== null || undefined}>
                <AreaField label="Area" area={choices.area} onChange={(next) => choose({ area: next })} />
                <p className="hint">
                  In degrees. {areaHint}{' '}
                  {viewer.place !== null && (
                    <button
                      type="button"
                      className="quiet"
                      onClick={() => {
                        const box = viewer.visibleBox();
                        if (box) choose({ area: areaOfView(box) });
                      }}
                    >
                      Use the map’s view
                    </button>
                  )}
                  {choices.area.some((side) => side !== null) && (
                    <button
                      type="button"
                      className="quiet"
                      onClick={() => choose({ area: [null, null, null, null] })}
                    >
                      Empty the area
                    </button>
                  )}
                </p>
                {areaProblem && (
                  <p className="mistake" role="alert">
                    {areaProblem}
                  </p>
                )}
              </div>
            )}
            <MoreOptions key={source.id} fields={fields} values={values}>
              {readings.filter(({ field }) => field.advanced).map(row)}
            </MoreOptions>
          </section>
          <section aria-label="Recording">
            <h3>Recording</h3>
            <div className="line" data-wrong={nameProblem !== null || undefined}>
              <label htmlFor={`${id}name`}>Name</label>
              <input
                id={`${id}name`}
                type="text"
                spellCheck={false}
                autoComplete="off"
                aria-invalid={nameProblem !== null}
                placeholder="Follows your choices"
                value={name}
                onChange={(event) => choose({ name: event.target.value.trim(), overwrite: false })}
              />
            </div>
            {exists && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={choices.overwrite}
                  onChange={(event) => choose({ overwrite: event.target.checked })}
                />
                Replace the recording with this name
              </label>
            )}
            {nameProblem && (
              <p className="mistake" role="alert">
                {nameProblem}
              </p>
            )}
            <div className="line">
              <span>Licence</span>
              <span>
                {source.licence.url ? (
                  <Outside href={source.licence.url}>{source.licence.name}</Outside>
                ) : (
                  source.licence.name
                )}
              </span>
            </div>
            {source.terms && (
              <div className="line terms" data-wrong={termsProblem !== null || undefined}>
                <span>Terms</span>
                <div>
                  <p>
                    <Text>{source.terms}</Text>
                  </p>
                  <label className="check">
                    <input
                      type="checkbox"
                      aria-invalid={termsProblem !== null}
                      checked={choices.agreed}
                      onChange={(event) => choose({ agreed: event.target.checked })}
                    />
                    I agree to these terms
                  </label>
                  {termsProblem && (
                    <p className="mistake" role="alert">
                      {termsProblem}
                    </p>
                  )}
                </div>
              </div>
            )}
          </section>
        </fieldset>
      </div>
      <div className="cost">
        {mistake && !isShownAtField ? (
          <>
            <p className="mistake" role="alert">
              <Text>{mistake.message}</Text>
            </p>
            <Traceback text={mistake.detail} />
          </>
        ) : (
          note && (
            <p role="status">
              <Text>{note}</Text>
            </p>
          )
        )}
        {last?.estimate && (
          <p>
            <Text>{last.estimate.text}</Text>
          </p>
        )}
        {request === null && unknown && <p className="hint">{unknown}</p>}
        {last?.refusal && !isShownAtField && (
          <p className={tried ? 'mistake' : 'hint'}>
            <Text>{inWords(last.refusal.message, fieldNamed(last.refusal.field))}</Text>
          </p>
        )}
      </div>
      <footer>
        <span className="spacer" />
        <button type="submit" className="primary" disabled={busy || !answer.enabled}>
          {busy ? 'One moment…' : 'Download'}
        </button>
      </footer>
    </form>
  );
}

function SourceChoice(props: {
  sources: RecordingSource[];
  chosen: RecordingSource;
  onChoose: (id: string) => void;
}) {
  const { sources, chosen, onChoose } = props;
  const id = useId();
  return (
    <section className="source-list" role="radiogroup" aria-labelledby={id}>
      <h3 id={id}>Source</h3>
      <ul>
        {sources.map((source) => (
          <li key={source.id}>
            <label>
              <input
                type="radio"
                name={id}
                checked={source === chosen}
                onChange={() => onChoose(source.id)}
              />
              <span className="name">{source.title}</span>
              {needs(source) && <span className="hint">{needs(source)}</span>}
            </label>
          </li>
        ))}
      </ul>
      <p className="hint">
        <Text>{chosen.note}</Text> <Outside href={chosen.url}>About this source</Outside>
        {/* With keys, the block for them has the link. */}
        {chosen.keys.length === 0 && chosen.keysUrl && !chosen.note.includes(chosen.keysUrl) && (
          <>
            {' '}
            · <Outside href={chosen.keysUrl}>Where to apply for access</Outside>
          </>
        )}
      </p>
    </section>
  );
}

/** What somebody has to bring. A source without keys that names a place for them lets only those in who have applied. */
function needs(source: RecordingSource): string | null {
  if (source.keys.length === 0) return source.keysUrl ? 'needs access' : null;
  return missingKeys(source).length > 0 ? 'needs your own key' : 'your key is set';
}

/** Quick enough to follow the typing, slow enough not to ask for every letter. */
const PATIENCE_MS = 350;

interface Estimated {
  estimate: SourceEstimate | null;
  /** Why these choices cannot work. Nobody has done anything wrong yet. */
  refusal: { message: string; field: string | null } | null;
}

/** What the source says about the choices, a moment after they were made. */
function useEstimate(
  source: string,
  request: EstimateRequest | null,
): Estimated & { last: Estimated | null; wantsArea: boolean } {
  const { sources } = useServices();
  const [found, setFound] = useState<(Estimated & { for: string; source: string }) | null>(null);
  const isFirst = useRef(true);
  const key = JSON.stringify([source, request]);
  useEffect(() => {
    if (request === null) return;
    const asking = new AbortController();
    const wait = isFirst.current ? 0 : PATIENCE_MS;
    isFirst.current = false;
    const timer = setTimeout(async () => {
      try {
        const estimate = await sources.estimate(source, request, asking.signal);
        setFound({ for: key, source, estimate, refusal: null });
      } catch (error) {
        if (isAbort(error) || asking.signal.aborted) return;
        // Without an answer from the server, the start will say what is wrong.
        const isRefused = error instanceof ApiError && error.status === 422;
        const refusal = isRefused ? { message: error.message, field: error.field } : null;
        setFound({ for: key, source, estimate: null, refusal });
      }
    }, wait);
    return () => {
      clearTimeout(timer);
      asking.abort();
    };
    // `key` stands for the choices.
  }, [sources, key]);
  const now = found?.for === key ? found : { estimate: null, refusal: null };
  // While the next answer is on its way, the last one stays in sight. That of another source would only mislead.
  const isNear = found !== null && request !== null && found.source === source;
  // Also while the area is being typed and there is nothing to ask for.
  const wantsArea = found?.source === source && found.refusal?.field === 'area';
  return { ...now, last: isNear ? found : null, wantsArea };
}

/** The first field with a mistake. */
function focusMistake(form: HTMLFormElement): void {
  reveal(
    form.querySelector<HTMLElement>(
      '.keys.missing input, [data-wrong] :is(input, select), [aria-invalid="true"]',
    ),
  );
}
