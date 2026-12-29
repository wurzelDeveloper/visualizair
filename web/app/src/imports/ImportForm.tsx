import { useId, useState } from 'react';
import type { InspectionAnswer } from '@visualizair/sdk';
import { count, plural } from '../format';
import { NumberField } from '../ui/NumberField';
import {
  areaMistake,
  nameMistake,
  questionKey,
  roleOf,
  withRole,
  type Answers,
  type Question,
} from './request';

interface ImportFormProps {
  found: InspectionAnswer;
  answers: Answers;
  onAnswers: (answers: Answers) => void;
  name: string;
  onName: (name: string) => void;
  /** Names that are taken. */
  datasets: string[];
  /**
   * One more, by the word of the server. Windows and macOS take "Hamburg" and "hamburg" for the same folder. It may be
   * free again in the meantime, so another attempt without replacing is allowed: the server decides.
   */
  taken: string | null;
  busy: boolean;
  /** What the server said to the last attempt. */
  mistake: string | null;
  onBack: () => void;
  onImport: (overwrite: boolean) => void;
}

const SIDES = ['West', 'South', 'East', 'North'];

/** What was found in the files, what is unclear, and what the dataset shall be called. */
export function ImportForm(props: ImportFormProps) {
  const { found, answers, onAnswers, name, onName, datasets, taken, busy, mistake, onBack, onImport } = props;
  const id = useId();
  const [tried, setTried] = useState(false);
  const [overwrite, setOverwrite] = useState(false);
  const isListed = datasets.includes(name);
  const exists = isListed || name === taken;
  const open = found.questions.filter((question) => !answers.questions[questionKey(question)]?.trim());
  const wrongName =
    nameMistake(name) ?? (isListed && !overwrite ? 'There is a dataset with this name already.' : null);
  const wrongArea = areaMistake(answers.area);
  const set = (patch: Partial<Answers>) => onAnswers({ ...answers, ...patch });
  return (
    <form
      className="import-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (open.length === 0 && !wrongName && !wrongArea) onImport(exists && overwrite);
      }}
    >
      <div className="scroll">
        <Found found={found} />
        {found.freeColumns.length > 0 && found.freeRoles.length > 0 && (
          <FurtherColumns found={found} answers={answers} onAnswers={onAnswers} />
        )}
        {found.questions.length > 0 && (
          <section aria-label="Questions">
            <h3>{found.questions.length === 1 ? 'One thing is unclear' : 'Some things are unclear'}</h3>
            {found.questions.map((question) => (
              <QuestionField
                key={questionKey(question)}
                question={question}
                answer={answers.questions[questionKey(question)] ?? ''}
                missing={tried && open.includes(question)}
                onAnswer={(answer) =>
                  set({ questions: { ...answers.questions, [questionKey(question)]: answer } })
                }
              />
            ))}
          </section>
        )}
        <section aria-label="Dataset">
          <h3>Dataset</h3>
          <div className="line">
            <label htmlFor={`${id}name`}>Name</label>
            <input
              id={`${id}name`}
              type="text"
              spellCheck={false}
              autoComplete="off"
              aria-invalid={tried && wrongName !== null}
              value={name}
              onChange={(event) => onName(event.target.value.trim())}
            />
          </div>
          {exists && (
            <label className="check">
              <input
                type="checkbox"
                checked={overwrite}
                onChange={(event) => setOverwrite(event.target.checked)}
              />
              Replace the dataset with this name
            </label>
          )}
          {tried && wrongName && <p className="mistake">{wrongName}</p>}
          {found.sourceName === null && (
            <div className="line">
              <label htmlFor={`${id}source`}>Source</label>
              <input
                id={`${id}source`}
                type="text"
                placeholder="Where the data comes from"
                value={answers.source}
                onChange={(event) => set({ source: event.target.value })}
              />
            </div>
          )}
          {found.licence === null && (
            <div className="line">
              <label htmlFor={`${id}licence`}>Licence</label>
              <input
                id={`${id}licence`}
                type="text"
                placeholder="Leave empty if you do not know it"
                value={answers.licence}
                onChange={(event) => set({ licence: event.target.value })}
              />
            </div>
          )}
          <div className="line area" role="group" aria-labelledby={`${id}area`}>
            <span id={`${id}area`}>Only this area</span>
            {/* Enter ends the typing here. It must not import before the number is taken over. */}
            <div onKeyDown={(event) => event.key === 'Enter' && event.preventDefault()}>
              {SIDES.map((side, i) => (
                <NumberField
                  key={side}
                  label={`${side} in degrees`}
                  placeholder={side}
                  value={answers.area[i] ?? null}
                  onChange={(value) => set({ area: answers.area.with(i, value) })}
                />
              ))}
            </div>
          </div>
          {wrongArea ? (
            tried && <p className="mistake">{wrongArea}</p>
          ) : (
            <p className="hint">
              In degrees. Leave it empty to import everything. Worldwide archives need an area.
            </p>
          )}
        </section>
      </div>
      {mistake && (
        <p className="mistake" role="alert">
          {mistake}
        </p>
      )}
      <footer>
        <button type="button" onClick={onBack} disabled={busy}>
          Other files
        </button>
        <span className="spacer" />
        {tried && open.length > 0 && <span className="mistake">Answer the questions first.</span>}
        <button type="submit" className="primary" disabled={busy}>
          {busy ? 'One moment…' : 'Import'}
        </button>
      </footer>
    </form>
  );
}

function Found({ found }: { found: InspectionAnswer }) {
  const { files, rows, sourceName, licence, columns, extras, freeColumns, notes } = found;
  const facts = [
    plural(files, 'file'),
    rows !== null && `about ${count(rows)} rows`,
    sourceName,
    licence,
  ].filter(Boolean);
  const hasUnits = columns.some(({ unit }) => unit);
  const hasEvidence = columns.some(({ evidence }) => evidence);
  return (
    <section aria-label="What was found">
      <p className="found">{facts.join(' · ')}</p>
      {columns.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Meaning</th>
              <th>Column</th>
              {hasUnits && <th>Unit</th>}
              {hasEvidence && <th>Note</th>}
            </tr>
          </thead>
          <tbody>
            {columns.map(({ role, name, unit, evidence }) => (
              <tr key={role}>
                <td>{role.replaceAll('_', ' ')}</td>
                <td>
                  <code>{name}</code>
                </td>
                {hasUnits && <td>{unit}</td>}
                {hasEvidence && <td className="hint">{evidence}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {extras.length > 0 && freeColumns.length === 0 && (
        <p className="hint">Further columns, kept as they are: {extras.join(', ')}</p>
      )}
      {notes.map((note) => (
        <p key={note} className="hint">
          {note}
        </p>
      ))}
    </section>
  );
}

/** Columns that nobody recognised. Only the user knows whether "FL" is the altitude. */
function FurtherColumns(props: Pick<ImportFormProps, 'found' | 'answers' | 'onAnswers'>) {
  const { found, answers, onAnswers } = props;
  const { freeColumns, freeRoles } = found;
  const id = useId();
  return (
    <details open={freeRoles.some(({ role }) => role === 'altitude')}>
      <summary>{plural(freeColumns.length, 'further column')}, kept as they are unless you say more</summary>
      <table>
        <thead>
          <tr>
            <th>Column</th>
            <th>Meaning</th>
            <th>Unit</th>
          </tr>
        </thead>
        <tbody>
          {freeColumns.map((column, i) => {
            const { role, unit } = roleOf(answers, column, freeRoles);
            const units = freeRoles.find((entry) => entry.role === role)?.units ?? [];
            const set = (next: string, nextUnit: string) =>
              onAnswers(withRole(answers, column, next, nextUnit, freeRoles));
            return (
              <tr key={column}>
                <td id={`${id}${i}`}>
                  <code>{column}</code>
                </td>
                <td>
                  <select
                    aria-label="Meaning"
                    aria-describedby={`${id}${i}`}
                    value={role}
                    onChange={(event) => set(event.target.value, '')}
                  >
                    <option value="">as it is</option>
                    {freeRoles.map((entry) => (
                      <option key={entry.role} value={entry.role}>
                        {entry.role.replaceAll('_', ' ')}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  {units.length > 0 && (
                    <select
                      aria-label="Unit"
                      aria-describedby={`${id}${i}`}
                      value={unit}
                      onChange={(event) => set(role, event.target.value)}
                    >
                      <option value="">find out</option>
                      {units.map((choice) => (
                        <option key={choice}>{choice}</option>
                      ))}
                    </select>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </details>
  );
}

function QuestionField(props: {
  question: Question;
  answer: string;
  missing: boolean;
  onAnswer: (answer: string) => void;
}) {
  const { question, answer, missing, onAnswer } = props;
  const id = useId();
  return (
    <div className="question">
      <label htmlFor={id}>{question.text}</label>
      {question.choices.length > 0 ? (
        <select
          id={id}
          aria-invalid={missing}
          value={answer}
          onChange={(event) => onAnswer(event.target.value)}
        >
          <option value="">Choose…</option>
          {question.choices.map((choice) => (
            <option key={choice}>{choice}</option>
          ))}
        </select>
      ) : (
        <input
          id={id}
          type="text"
          aria-invalid={missing}
          value={answer}
          onChange={(event) => onAnswer(event.target.value)}
        />
      )}
    </div>
  );
}
