import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import {
  ApiError,
  cssVariables,
  legend,
  type AeroSetInfo,
  type DatasetSummary,
  type ImportSettings,
  type LoadProgress,
  type OpenDataset,
  type StyleAnswer,
  type ViewerApi,
  type ViewerState,
} from '@visualizair/sdk';
import { AddDialog } from './airspace/AddDialog';
import { AirspaceLegend, PointLegend, ProcedureLegend } from './airspace/AirspaceLegend';
import { useCardInset } from './airspace/Card';
import { MapCard, type Click } from './airspace/MapCard';
import { keepAero, NOTHING_MARKED, setAero } from './airspace/useAero';
import { useAeroAdd } from './airspace/useAeroAdd';
import { useAeroWork } from './airspace/useAeroWork';
import { Drawer } from './analyses/Drawer';
import { LargeViewContext, type LargeView } from './analyses/hooks';
import { ResultLabel } from './analyses/ResultLabel';
import { ResultLegends } from './analyses/ResultLegends';
import { Legend } from './colour/Legend';
import { useShown } from './filters/FlightCount';
import { Details } from './details/Details';
import { setFilter } from './filters/filterState';
import {
  LookContext,
  ServicesContext,
  useCorner,
  useCurrent,
  useMediaQuery,
  useServices,
  useSelect,
  useSetting,
  useStateKey,
  useViewerEvent,
} from './hooks';
import { ExportDialog } from './exports/ExportDialog';
import { useExport } from './exports/useExport';
import { ImportDialog } from './imports/ImportDialog';
import { useImport } from './imports/useImport';
import type { Services } from './services';
import { datasetInAddress, keepView, keptView } from './reload';
import { useShortcuts } from './shortcuts';
import { Sidebar, SIDEBAR_WIDTH, type Tab } from './Sidebar';
import { Attribution } from './status/Attribution';
import { EmptyMap } from './status/EmptyMap';
import { HoverLabel } from './status/HoverLabel';
import { LoadStatus } from './status/LoadStatus';
import { NoticeBox, StyleProblems, type Notice } from './status/Notices';
import { NoAccess, NoDatasets, Welcome } from './status/Welcome';
import { step, Timeline } from './timeline/Timeline';
import { Help } from './topbar/Help';
import { TopBar } from './topbar/TopBar';
import './styles/base.css';
import './styles/layout.css';

/** Wide enough for the side panel beside the map. */
const ROOMY = '(min-width: 900px)';

type Connect = (map: HTMLElement) => Promise<Services>;

/** The frame around the map. The map element is created first, because the viewer needs it. */
export function App({ connect }: { connect: Connect }) {
  const map = useRef<HTMLDivElement>(null);
  const [services, setServices] = useState<Services | null>(null);
  const [failure, setFailure] = useState<{ error: unknown } | null>(null);

  useEffect(() => {
    let viewer: ViewerApi | null = null;
    let left = false;
    connect(map.current!).then(
      (made) => {
        viewer = made.viewer;
        if (left) viewer.destroy();
        else setServices(made);
      },
      (error: unknown) => setFailure({ error }),
    );
    return () => {
      left = true;
      viewer?.destroy();
    };
  }, [connect]);

  return (
    <>
      <div className="map" ref={map} />
      {services && (
        <ServicesContext value={services}>
          <Page map={map.current!} />
        </ServicesContext>
      )}
      {failure && (
        <main className="stage">
          <Failure error={failure.error} onRetry={() => location.reload()} />
        </main>
      )}
    </>
  );
}

type Datasets =
  { state: 'loading' } | { state: 'ready'; list: DatasetSummary[] } | { state: 'failed'; error: unknown };

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

function Page({ map }: { map: HTMLElement }) {
  const { viewer, ...services } = useServices();
  const look = useLook();
  const current = useCurrent();
  const [datasets, setDatasets] = useState<Datasets>({ state: 'loading' });
  const [notices, setNotices] = useState<Notice[]>([]);
  const roomy = useMediaQuery(ROOMY);
  const [sidebar, setSidebar] = useState(roomy);
  const [tab, setTab] = useSetting<Tab>('tab', 'filters');
  const [bare, setBare] = useState(false);
  const [help, setHelp] = useState(false);
  const [importing, setImporting] = useState(false);
  const [large, setLarge] = useState<LargeView | null>(null);
  const [drawing, setDrawing] = useState(false);
  const [tooFew, setTooFew] = useState(false);
  useViewerEvent('tooFewCorners', () => setTooFew(true));
  // A result may have nothing to draw. Without this it would arrive unseen.
  useViewerEvent('notebook', () => {
    setTab('analyses');
    setSidebar(true);
  });
  const search = useRef<HTMLInputElement>(null);
  const hasSelection = useSelect('selection', (state) => state.selection.length > 0);

  // Without room for both, the details take the place of the list from which the flight was chosen.
  useEffect(() => {
    if (hasSelection && !roomy) setSidebar(false);
  }, [hasSelection, roomy]);

  // ---------------------------------------------------------------- messages

  const nextId = useRef(0);
  const notify = useCallback((notice: Omit<Notice, 'id'>) => {
    const id = nextId.current++;
    // The same message again replaces the old one, and three are enough to read.
    setNotices((list) =>
      [...list.filter((entry) => entry.text !== notice.text), { ...notice, id }].slice(-3),
    );
    if (notice.kind === 'info' && !notice.action)
      setTimeout(() => setNotices((list) => list.filter((entry) => entry.id !== id)), 4000);
  }, []);
  const inform = useCallback((text: string) => notify({ kind: 'info', text }), [notify]);
  useViewerEvent('notice', inform);
  useViewerEvent('error', ({ message, detail }) => notify({ kind: 'error', text: message, detail }));

  // ---------------------------------------------------------------- datasets

  const open = useCallback(
    async (id: string, state?: Partial<ViewerState>) => {
      try {
        await viewer.openDataset(id, state);
        history.replaceState(null, '', `#${encodeURIComponent(id)}`);
      } catch (error) {
        notify({ kind: 'error', text: messageOf(error) });
      }
    },
    [viewer, notify],
  );
  const load = useCallback(async () => {
    setDatasets({ state: 'loading' });
    try {
      const list = await services.datasets();
      setDatasets({ state: 'ready', list });
      const wanted = datasetInAddress(location.hash);
      const first = list.find(({ id }) => id === wanted) ?? list[0];
      if (first) await open(first.id, keptView(first.id));
    } catch (error) {
      setDatasets({ state: 'failed', error });
    }
  }, [services.datasets, open]);
  // Before the first recording opens, so that a kept view comes later and wins.
  useEffect(() => keepAero(viewer), [viewer]);
  useEffect(() => void load(), [load]);
  useEffect(() => keepView(viewer.store), [viewer]);
  useViewerEvent('datasets', (list) => {
    setDatasets({ state: 'ready', list });
    if (!viewer.current && list[0]) void open(list[0].id);
  });
  useEffect(() => {
    document.title = current ? `${current.detail.title} · visualizAIR` : 'visualizAIR';
  }, [current?.detail.title]);

  const imported = (id: string) => {
    const wasWatching = importing || !viewer.current;
    setImporting(false);
    if (wasWatching) void open(id);
    // Whoever closed the dialog works on something else by now.
    else
      notify({
        kind: 'info',
        text: `The import of “${id}” is done.`,
        action: { label: 'Open it', run: () => void open(id) },
      });
  };
  const process = useImport(imported);
  const { settings } = services.imports;
  const onImport = settings.enabled ? () => setImporting(true) : null;

  // ---------------------------------------------------------------- export

  const [exporting, setExporting] = useState(false);
  const exported = useExport(exporting, (problem) =>
    notify({
      kind: problem === null ? 'info' : 'error',
      text: problem === null ? 'The export is ready.' : `The export has failed. ${problem}`,
      action: problem === null ? { label: 'Save the file', run: () => void saveExport.current() } : undefined,
    }),
  );
  // The message may stay for a long time, and then has to know the file that is ready now.
  const saveExport = useRef(exported.save);
  saveExport.current = exported.save;

  // ---------------------------------------------------------------- aeronautical data

  const [adding, setAdding] = useState(false);
  const showsAirspace = sidebar && !bare && tab === 'airspace';
  const aeroWork = useAeroWork((job) => {
    // The panel shows how it ended, unless somebody is elsewhere by now.
    if (showsAirspace || adding || job.state === 'cancelled') return;
    if (job.state === 'failed')
      notify({ kind: 'error', text: job.error?.message ?? 'The data could not be loaded.' });
    else inform('The aeronautical data is ready.');
  });
  const add = useAeroAdd(() => setAdding(false));
  const onAddAero =
    settings.folders.length > 0
      ? (replace?: AeroSetInfo) => {
          add.prepare(replace ?? null);
          setAdding(true);
        }
      : null;
  const [clicked, setClicked] = useState<Click | null>(null);
  /** Shows what is there, and returns how much. Procedures and points are looked for around the pixel. */
  const lookAt = (longitude: number, latitude: number, pixel?: [x: number, y: number]): number => {
    const procedures = pixel ? viewer.aero.proceduresAt(...pixel) : [];
    const points = pixel ? viewer.aero.pointsAt(...pixel) : [];
    const airspaces = viewer.aero.at(longitude, latitude);
    const found = procedures.length + points.length + airspaces.length;
    const shows = procedures.length > 0 ? 'procedures' : 'airspaces';
    setClicked(found > 0 ? { longitude, latitude, procedures, points, shows } : null);
    const { selected, selectedProcedure } = viewer.store.get().aero;
    // One alone needs no further click.
    const next =
      procedures.length === 1
        ? { ...NOTHING_MARKED, selectedProcedure: procedures[0]!.ref }
        : procedures.length === 0 && airspaces.length === 1
          ? { ...NOTHING_MARKED, selected: airspaces[0]!.ref }
          : NOTHING_MARKED;
    if (next !== NOTHING_MARKED || selected || selectedProcedure) setAero(viewer, next);
    if (found > 0 && !roomy) setSidebar(false);
    return found;
  };
  useViewerEvent('click', ({ longitude, latitude, x, y }) => void lookAt(longitude, latitude, [x, y]));
  useViewerEvent('dataset', () => setClicked(null));
  const marked = useSelect('aero', ({ aero }) => aero.selected !== null || aero.selectedProcedure !== null);
  const hasCard = current !== null && !bare && !drawing && (clicked !== null || marked);
  useCardInset(map, hasCard);
  const closeCard = () => {
    setClicked(null);
    if (marked) setAero(viewer, NOTHING_MARKED);
  };

  const isOpening =
    !current && (datasets.state === 'loading' || (datasets.state === 'ready' && datasets.list.length > 0));

  // ---------------------------------------------------------------- actions

  const draw = async () => {
    if (!roomy) setSidebar(false);
    setDrawing(true);
    setTooFew(false);
    try {
      const polygon = await viewer.drawPolygon();
      if (polygon) setFilter(viewer, { area: { polygon } });
    } finally {
      setDrawing(false);
    }
  };
  const show = (mode: '2d' | '3d') => viewer.store.set({ view: { ...viewer.store.get().view, mode } });
  useShortcuts(
    current
      ? {
          ' ': () => (viewer.playback.playing ? viewer.playback.pause() : viewer.playback.play()),
          '[': () => step(viewer, -1),
          ']': () => step(viewer, 1),
          '/': () => {
            // The field may have to appear first, and at once: the next key is already meant for it.
            flushSync(() => {
              setBare(false);
              setSidebar(true);
            });
            search.current?.select();
          },
          f: () => viewer.fitDataset(),
          g: () => {
            const last = viewer.store.get().selection.at(-1);
            if (last !== undefined) viewer.flyToFlight(last);
          },
          a: () => {
            const middle = viewer.middle();
            // The card has to be there before it can take the focus.
            const count = middle ? flushSync(() => lookAt(...middle)) : 0;
            if (count > 0) document.querySelector<HTMLElement>('.airspace-card li > button')?.focus();
            else inform('No airspace is shown in the middle of the map.');
          },
          h: () => setBare(!bare),
          2: () => show('2d'),
          3: () => show('3d'),
          t: () => viewer.store.set({ showTracks: !viewer.store.get().showTracks }),
          '?': () => setHelp(true),
          Escape: () => {
            if (drawing) viewer.cancelDrawing();
            else if (viewer.store.get().selection.length > 0) viewer.store.set({ selection: [] });
            else if (clicked || marked) closeCard();
            else setLarge(null);
          },
        }
      : { '?': () => setHelp(true) },
  );

  const largeView = useMemo(
    () => ({
      view: large,
      open(view: LargeView | null) {
        setLarge(view);
        // On a small window the side panel lies over the map, and so over what was just opened.
        if (view && !roomy) setSidebar(false);
      },
    }),
    [large, roomy],
  );
  return (
    <LookContext value={look.count}>
      <LargeViewContext value={largeView}>
        <TopBar
          datasets={datasets.state === 'ready' ? datasets.list : []}
          current={current}
          sidebar={sidebar && !bare}
          onSidebar={() => {
            setSidebar(!sidebar || bare);
            setBare(false);
          }}
          onOpen={(id) => void open(id)}
          onHelp={() => setHelp(true)}
          onNotice={inform}
          onImport={onImport}
          importing={process.state.job?.progress ?? null}
          onExport={() => setExporting(true)}
          exporting={exported.state.step === 'running' ? exported.state.job!.progress : null}
        />
        {current && sidebar && !bare && (
          <Sidebar
            current={current}
            tab={tab}
            onTab={setTab}
            search={search}
            onDraw={() => void draw()}
            onExport={() => setExporting(true)}
            aeroWork={aeroWork}
            onAddAero={onAddAero}
          />
        )}
        <main className="stage" data-details={hasSelection && !bare}>
          {current && !bare && !drawing && <HoverLabel current={current} map={map} />}
          {current && !bare && !drawing && <ResultLabel map={map} />}
          <div className="notices">
            {drawing && (
              <NoticeBox kind="info">
                {tooFew
                  ? 'An area needs at least three corners. Click the next one.'
                  : 'Click the corners of the area. A double click or Enter closes it.'}{' '}
                <button type="button" className="quiet" onClick={() => viewer.cancelDrawing()}>
                  Cancel
                </button>
              </NoticeBox>
            )}
            {look.answer && <StyleProblems answer={look.answer} flights={current?.flights ?? null} />}
            {notices.map(({ id, kind, text, detail, action }) => (
              <NoticeBox
                key={id}
                kind={kind}
                onClose={() => setNotices((list) => list.filter((entry) => entry.id !== id))}
              >
                {text}
                {detail && <span className="hint"> {detail}</span>}
                {action && (
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => {
                      action.run();
                      setNotices((list) => list.filter((entry) => entry.id !== id));
                    }}
                  >
                    {action.label}
                  </button>
                )}
              </NoticeBox>
            ))}
          </div>
          <Foot current={current} bare={bare} drawing={drawing} look={look} hasCard={hasCard} />
          {hasCard && (
            <MapCard
              click={clicked}
              onShow={(shows) => setClicked(clicked && { ...clicked, shows })}
              onClose={closeCard}
            />
          )}
          {current && hasSelection && !bare && <Details current={current} onNotice={inform} />}
          {current && !bare && <Drawer />}
          {!current && (
            <Start
              datasets={datasets}
              onRetry={() => void load()}
              settings={settings}
              onImport={() => setImporting(true)}
            />
          )}
        </main>
        {current && !bare && <Timeline />}
        {isOpening && <Reserved />}
        <Help open={help} onClose={() => setHelp(false)} />
        <AddDialog open={adding} onClose={() => setAdding(false)} add={add} />
        {current && (
          <ExportDialog
            current={current}
            open={exporting}
            onClose={() => setExporting(false)}
            process={exported}
          />
        )}
        <ImportDialog
          open={importing}
          onClose={() => setImporting(false)}
          process={process}
          datasets={datasets.state === 'ready' ? datasets.list.map(({ id }) => id) : []}
        />
      </LargeViewContext>
    </LookContext>
  );
}

/** Takes the room of the panels while a recording is opened, so that the first view fits what stays of the map. */
function Reserved() {
  const [width] = useSetting('sidebarWidth', SIDEBAR_WIDTH);
  const roomy = useMediaQuery(ROOMY);
  return (
    <>
      {roomy && <div className="sidebar" style={{ width }} />}
      <div className="timeline">
        <div className="timeline-bar" />
        <div className="timeline-plot" />
      </div>
    </>
  );
}

interface StartProps {
  datasets: Datasets;
  onRetry: () => void;
  settings: ImportSettings;
  onImport: () => void;
}

function Start({ datasets, onRetry, settings, onImport }: StartProps) {
  if (datasets.state === 'failed') return <Failure error={datasets.error} onRetry={onRetry} />;
  if (datasets.state === 'ready' && datasets.list.length === 0)
    return <NoDatasets settings={settings} onImport={onImport} />;
  return (
    <p className="opening" role="status">
      Opening the recording…
    </p>
  );
}

/** Why there is no page to show, and what to do. */
function Failure({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  if (!(error instanceof ApiError))
    return (
      <Welcome title="The map could not start">
        <p>{messageOf(error)}</p>
        <p>It needs a browser with WebGL 2 and graphics acceleration switched on.</p>
      </Welcome>
    );
  if (error.status === 401 || error.status === 403) return <NoAccess />;
  return (
    <Welcome title={error.status === 0 ? 'No connection to the server' : 'The server has a problem'}>
      <p>{error.message}</p>
      <button type="button" onClick={onRetry}>
        Try again
      </button>
    </Welcome>
  );
}

interface FootProps {
  current: OpenDataset | null;
  bare: boolean;
  drawing: boolean;
  look: Look;
  hasCard: boolean;
}

/** What lies on the lower edge of the map, and in its middle if it is empty. */
function Foot(props: FootProps) {
  const { current, bare, drawing, look, hasCard } = props;
  const foot = useRef<HTMLDivElement>(null);
  useCorner(foot, hasCard);
  // Here and not in LoadStatus: the first message comes before there is a dataset to show.
  const [progress, setProgress] = useState<LoadProgress | null>(null);
  // During playback it comes with every step of the clock and mostly says the same again.
  useViewerEvent('progress', (next) => setProgress((old) => (isSame(old, next) ? old : next)));
  if (!current) return null;
  const loading = !progress || (progress.fraction < 1 && progress.error === null);
  return (
    <>
      {!bare && !drawing && <EmptyMap current={current} loading={loading} />}
      <div className="stage-foot" ref={foot}>
        {!bare && (
          <div className="legends">
            <ResultLegends />
            <ProcedureLegend />
            <PointLegend />
            <AirspaceLegend />
            <LegendOnMap answer={look.answer} look={look.count} />
          </div>
        )}
        <div>
          {!bare && <LoadStatus current={current} progress={progress} />}
          <Attribution detail={current.detail} />
        </div>
      </div>
    </>
  );
}

const isSame = (a: LoadProgress | null, b: LoadProgress) => JSON.stringify(a) === JSON.stringify(b);

function LegendOnMap({ answer, look }: { answer: StyleAnswer | null; look: number }) {
  const { viewer } = useServices();
  const current = useCurrent()!;
  const overrides = useStateKey('style');
  const { flights } = current;
  const shown = useShown();
  const model = useMemo(
    () => answer && legend(answer[viewer.mode], overrides, flights, shown),
    // `look` stands for the mode.
    [answer, viewer, look, overrides, flights, shown],
  );
  return model && <Legend model={model} current={current} />;
}

interface Look {
  count: number;
  answer: StyleAnswer | null;
}

/** Puts the colours of the style file on the page. `count` grows with every change. */
function useLook(): Look {
  const { viewer } = useServices();
  const [look, setLook] = useState({ count: 0, answer: viewer.style });
  useEffect(() => {
    const apply = () => {
      const { style, mode } = viewer;
      const root = document.documentElement;
      root.dataset.mode = mode;
      if (style)
        for (const [name, value] of Object.entries(cssVariables(style[mode])))
          root.style.setProperty(name, value);
      setLook(({ count }) => ({ count: count + 1, answer: style }));
    };
    apply();
    // The viewer also tells of a change between dark and light, by the user or by the system.
    return viewer.on('style', apply);
  }, [viewer]);
  return look;
}
