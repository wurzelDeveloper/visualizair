import { useEffect, useRef, useState } from 'react';
import type { AnalysisInfo, PanelInfo, PluginInfo, PluginProblem } from '@visualizair/sdk';
import { useSetting, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { useAnalyses, usePlugins } from './hooks';
import { PanelCard } from './PanelCard';
import { ParamForm } from './ParamForm';
import { ResultCard, Traceback } from './ResultCard';
import './analyses.css';

/** The results, all that can be run, or the form of one analysis. */
type View = 'results' | 'list' | { form: string };

/** Everything around analyses: choose one, set it up, and read what it found. */
export function AnalysesPanel() {
  const { analyses } = useViewer();
  const plugins = usePlugins();
  const shown = useAnalyses();
  const [openPanels, setOpenPanels] = useSetting<string[]>('panels', []);
  const [view, setView] = useState<View>('results');
  /** The panel that was just opened. It stands below the results, so it has to be brought into view. */
  const [newPanel, setNewPanel] = useState<string | null>(null);
  useEffect(() => void plugins.loadPanels(), [plugins]);

  const box = useRef<HTMLDivElement>(null);
  /** Selector of what gets the focus next. What had it goes away with the view it was in. */
  const goal = useRef<string | null>(null);
  useEffect(() => {
    if (goal.current) box.current?.querySelector<HTMLElement>(goal.current)?.focus();
    goal.current = null;
  });
  const go = (next: View, focus: string) => {
    goal.current = focus;
    setView(next);
  };

  // Also when a plugin, a notebook or a saved view brought it.
  const names = shown.map(({ analysis }) => analysis).join(' ');
  const before = useRef(names);
  useEffect(() => {
    const known = before.current.split(' ');
    if (names.split(' ').some((name) => name !== '' && !known.includes(name))) setView('results');
    before.current = names;
  }, [names]);

  const panels = plugins.panels.filter((panel) => openPanels.includes(panelKey(panel)));
  const hasResults = shown.length > 0 || panels.length > 0;
  const infos = new Map<string, AnalysisInfo>(
    plugins.list.flatMap((plugin) => plugin.analyses.map((info) => [`${plugin.id}.${info.id}`, info])),
  );

  if (typeof view === 'object') {
    const info = infos.get(view.form);
    if (info)
      return (
        <div ref={box} className="analyses scroll">
          <section className="section" aria-label={info.title}>
            <header className="form-head">
              <IconButton icon="left" label="Back" onClick={() => go('list', entryOf(view.form))} />
              <h3 tabIndex={-1}>{info.title}</h3>
            </header>
            {info.description && <p className="hint description">{info.description}</p>}
            <ParamForm
              info={info}
              name={view.form}
              params={shown.find(({ analysis }) => analysis === view.form)?.params ?? {}}
              onRun={(params) => {
                analyses.run(view.form, params);
                go('results', entryOf(view.form));
              }}
            />
          </section>
        </div>
      );
  }
  const showsList = view !== 'results' || !hasResults;
  return (
    // Its own element for each view, so that each begins at its top.
    <div key={showsList ? 'list' : 'results'} ref={box} className="analyses scroll">
      <Problems problems={plugins.problems.filter(({ hint }) => !hint)} />
      {showsList ? (
        <AnalysisList
          plugins={plugins.list}
          panels={plugins.panels}
          shown={[...shown.map(({ analysis }) => analysis), ...panels.map(panelKey)]}
          hints={plugins.problems.filter(({ hint }) => hint)}
          onBack={hasResults ? () => go('results', FIRST_BUTTON) : null}
          onAnalysis={(form) => go({ form }, 'h3')}
          onPanel={(key) => {
            setOpenPanels([...openPanels.filter((entry) => entry !== key), key]);
            setNewPanel(key);
            setView('results');
          }}
        />
      ) : (
        <>
          <div className="more-analyses">
            <button type="button" onClick={() => go('list', FIRST_BUTTON)}>
              <Icon name="plus" />
              Another analysis
            </button>
          </div>
          {shown.map((entry) => (
            <ResultCard
              key={entry.analysis}
              shown={entry}
              info={infos.get(entry.analysis) ?? null}
              onClose={() => {
                goal.current = FIRST_BUTTON;
                analyses.close(entry.analysis);
              }}
            />
          ))}
          {panels.map((panel) => (
            <PanelCard
              key={panelKey(panel)}
              info={panel}
              isNew={panelKey(panel) === newPanel}
              onClose={() => setOpenPanels(openPanels.filter((key) => key !== panelKey(panel)))}
            />
          ))}
        </>
      )}
    </div>
  );
}

/** An analysis in the list, or its result. */
const entryOf = (name: string) => `[data-entry="${name}"]`;
const FIRST_BUTTON = 'button';

const panelKey = ({ plugin, panel }: PanelInfo) => `${plugin}/${panel}`;

interface AnalysisListProps {
  plugins: readonly PluginInfo[];
  panels: readonly PanelInfo[];
  /** Names of what is open already. */
  shown: string[];
  /** What the server says about writing the first plugin. */
  hints: readonly PluginProblem[];
  onBack: (() => void) | null;
  onAnalysis: (name: string) => void;
  onPanel: (key: string) => void;
}

function AnalysisList({ plugins, panels, shown, hints, onBack, onAnalysis, onPanel }: AnalysisListProps) {
  const entriesOf = (plugin: PluginInfo) => [
    ...plugin.analyses.map((info: AnalysisInfo) => ({
      key: `${plugin.id}.${info.id}`,
      title: info.title,
      description: info.description,
      open: onAnalysis,
    })),
    ...panels
      .filter((panel) => panel.plugin === plugin.id)
      .map((panel) => ({
        key: panelKey(panel),
        title: panel.title,
        description: panel.description || 'Panel',
        open: onPanel,
      })),
  ];
  // The ones that come with visualizAIR need no name of a plugin above them.
  const groups = [
    { key: '', title: null, entries: plugins.filter(({ bundled }) => bundled).flatMap(entriesOf) },
    ...plugins
      .filter(({ bundled }) => !bundled)
      .map((plugin) => ({ key: plugin.id, title: plugin.title, entries: entriesOf(plugin) })),
  ].filter(({ entries }) => entries.length > 0);
  return (
    <>
      {onBack && (
        <div className="form-head back">
          <IconButton icon="left" label="Back to the results" onClick={onBack} />
          <h3>Analyses</h3>
        </div>
      )}
      {groups.map(({ key, title, entries }) => (
        <section key={key} className="analysis-group" aria-label={title ?? 'Analyses'}>
          {title && <h3>{title}</h3>}
          <ul>
            {entries.map((entry) => (
              <li key={entry.key}>
                <button type="button" data-entry={entry.key} onClick={() => entry.open(entry.key)}>
                  <span className="title">
                    {entry.title}
                    {shown.includes(entry.key) && <span className="hint">shown</span>}
                  </span>
                  {entry.description && <span className="hint">{entry.description}</span>}
                  <Icon name="right" />
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {hints.length > 0 ? (
        hints.map(({ message }) => (
          <p key={message} className="hint own-analysis">
            {message}
          </p>
        ))
      ) : (
        <p className="hint own-analysis">
          Write your own in Python: start with <code>visualizair plugin new my-analysis</code>. It appears
          here by itself.
        </p>
      )}
    </>
  );
}

/** The end of a path: enough to know the file, and it fits into the line. */
const shortPath = (path: string, parts: number) => path.split(/[\\/]/).slice(-parts).join('/');

/** What is wrong with plugins, for whoever writes them: where it is, and the way there. */
function Problems({ problems }: { problems: readonly PluginProblem[] }) {
  if (problems.length === 0) return null;
  return (
    <ul className="plugin-problems" aria-label="Problems of plugins">
      {problems.map(({ plugin, message, file, line, detail }, i) => (
        <li key={i} role="alert">
          <Icon name="warning" />
          <div>
            <p>
              {!message.includes(plugin) && <strong title={plugin}>{shortPath(plugin, 1)} </strong>}
              {message}
            </p>
            {file && (
              <p className="hint path" title={file}>
                {shortPath(file, 2)}
                {line !== null && `, line ${line}`}
              </p>
            )}
            <Traceback text={detail} />
          </div>
        </li>
      ))}
    </ul>
  );
}
