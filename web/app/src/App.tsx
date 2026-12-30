import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import type { AeroSetInfo, ViewerApi } from '@visualizair/sdk';
import { AddDialog } from './airspace/AddDialog';
import { AirspaceSidebar, NoAirspaces } from './airspace/AirspaceMode';
import { useCardInset } from './airspace/Card';
import { MapCard, type Click } from './airspace/MapCard';
import { NOTHING_MARKED, setAero } from './airspace/useAero';
import { useAeroAdd } from './airspace/useAeroAdd';
import { useAeroWork } from './airspace/useAeroWork';
import { AIRSPACE_ONLY } from './airspace/words';
import { Drawer } from './analyses/Drawer';
import { LargeViewContext, type LargeView } from './analyses/hooks';
import { ResultLabel } from './analyses/ResultLabel';
import { useLook } from './colour/useLook';
import { Details } from './details/Details';
import { setFilter } from './filters/filterState';
import {
  LookContext,
  ServicesContext,
  useCurrent,
  useMediaQuery,
  usePlace,
  useServices,
  useSelect,
  useSetting,
  useViewerEvent,
} from './hooks';
import { ExportDialog } from './exports/ExportDialog';
import { useExport } from './exports/useExport';
import { SignIn } from './downloads/Running';
import { originOf } from './downloads/request';
import { useDownload } from './downloads/useDownload';
import { SourcesContext, useSources } from './downloads/useSources';
import { ImportDialog, isDownloading, type Way } from './imports/ImportDialog';
import { useImport } from './imports/useImport';
import { arrivalOf, usePlaces } from './remember/usePlaces';
import type { Services } from './services';
import { LabelsProvider, useLabelsOfPage, useUnsaved } from './labels/useLabels';
import { goToLabels } from './labels/focus';
import { UnsavedLabels } from './labels/UnsavedLabels';
import { useShortcuts, type Shortcuts } from './shortcuts';
import { Sidebar, type Tab } from './Sidebar';
import { Broken } from './status/Broken';
import { Foot } from './status/Foot';
import { HoverLabel } from './status/HoverLabel';
import { NoticeBox, NoticeList, StyleProblems, useNotices } from './status/Notices';
import { Failure, Reserved, Start } from './status/Start';
import { ROOMY } from './styles/sizes';
import { step, Timeline } from './timeline/Timeline';
import { Help } from './topbar/Help';
import { TopBar } from './topbar/TopBar';
import './styles/base.css';
import './styles/layout.css';

type Connect = (map: HTMLElement) => Promise<Services>;

const ABOUT_DOWNLOAD = 'about download';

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
          <Broken>
            <Page map={map.current!} />
          </Broken>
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

function Page({ map }: { map: HTMLElement }) {
  const { viewer, ...services } = useServices();
  const look = useLook();
  const current = useCurrent();
  const place = usePlace();
  const notices = useNotices();
  const { notify, inform } = notices;
  useViewerEvent('notice', inform);
  useViewerEvent('error', ({ message, detail }) => notify({ kind: 'error', text: message, detail }));
  const places = usePlaces(notices);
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
  const warn = useCallback((text: string) => notify({ kind: 'error', text }), [notify]);
  const labels = useLabelsOfPage(warn);
  useUnsaved(labels);
  const showLabels = () => {
    setTab('labels');
    setSidebar(true);
    setBare(false);
  };
  const search = useRef<HTMLInputElement>(null);
  const hasSelection = useSelect('selection', (state) => state.selection.length > 0);

  // Without room for both, the details take the place of the list from which the flight was chosen.
  useEffect(() => {
    if (hasSelection && !roomy) setSidebar(false);
  }, [hasSelection, roomy]);

  // ---------------------------------------------------------------- recordings

  const { datasets, open } = places;
  const recordings = datasets.state === 'ready' ? datasets.list : [];
  useEffect(() => {
    const title = current?.detail.title ?? (place === 'airspace' ? AIRSPACE_ONLY : null);
    document.title = title ? `${title} · visualizAIR` : 'visualizAIR';
  }, [place, current?.detail.title]);
  // What was about flights is not to come back with the next recording.
  useViewerEvent('place', (next) => {
    if (next !== 'airspace') return;
    setExporting(false);
    setLarge(null);
  });

  const sources = useSources();
  const { settings } = services.imports;
  const [way, setWay] = useState<Way>('files');
  const add = (next: Way) => {
    setWay(next);
    setImporting(true);
  };
  const arrived = (what: Way, id: string) => {
    const wasWatching = (importing && way === what) || viewer.place === null;
    if (wasWatching) {
      setImporting(false);
      open(id);
    }
    // Whoever closed the dialog works on something else by now.
    else
      notify({
        kind: 'info',
        text: `The ${what === 'files' ? 'import' : 'download'} of “${id}” is done.`,
        topic: arrivalOf(id),
        action: { label: 'Open it', run: () => open(id) },
      });
  };
  const process = useImport((id) => arrived('files', id));
  const onImport = settings.enabled ? () => add('files') : null;

  /** Downloaded while this page was there, and not opened yet. */
  const unread = useRef(new Set<string>());
  const download = useDownload({
    onDone: (id) => {
      unread.current.add(id);
      arrived('download', id);
    },
    onFailed: (text) => {
      if (importing && way === 'download') return;
      const action = { label: 'Show the download', run: () => add('download') };
      notify({ kind: 'error', text, action });
    },
    onCancelled: (text) => {
      if (!(importing && way === 'download')) notify({ kind: 'error', text });
    },
    onRefused: () => void sources.refresh(),
  });
  // What was missing at the source is said once. Later it stands beside the licence.
  useViewerEvent('dataset', (opened) => {
    // What was said about another recording is not to be taken for this one.
    notices.dismiss(ABOUT_DOWNLOAD);
    if (!opened || !unread.current.delete(opened.detail.id)) return;
    const notes = originOf(opened.detail.manifest)?.notes ?? [];
    if (notes.length > 0)
      notify({
        ...{ kind: 'info', stays: true, topic: ABOUT_DOWNLOAD },
        text: `About the download of “${opened.detail.title}”: ${notes.join(' ')}`,
        detail: 'You find this again with a click on the source, at the lower edge of the map.',
      });
  });
  const onDownload = sources.all.length > 0 || download.state.jobs.length > 0 ? () => add('download') : null;
  const waiting = download.state.jobs.find((job) => job.signIn !== null);
  const seesDownload = importing && way === 'download' && isDownloading(download);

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
  const showsAirspace = sidebar && !bare && (tab === 'airspace' || place === 'airspace');
  const aeroWork = useAeroWork((job) => {
    // The panel shows how it ended, unless somebody is elsewhere by now.
    if (showsAirspace || adding || job.state === 'cancelled') return;
    if (job.state === 'failed')
      notify({ kind: 'error', text: job.error?.message ?? 'The data could not be loaded.' });
    else inform('The aeronautical data is ready.');
  });
  const addAero = useAeroAdd(() => setAdding(false));
  const onAddAero =
    settings.folders.length > 0
      ? (replace?: AeroSetInfo) => {
          addAero.prepare(replace ?? null);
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
  const hasCard = place !== null && !bare && !drawing && (clicked !== null || marked);
  useCardInset(map, hasCard);
  const closeCard = () => {
    setClicked(null);
    if (marked) setAero(viewer, NOTHING_MARKED);
  };

  const opening = place === null ? places.opening : null;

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
  const onMap: Shortcuts = {
    f: () => viewer.fitDataset(),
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
    Escape: () => {
      if (drawing) viewer.cancelDrawing();
      else if (viewer.store.get().selection.length > 0) viewer.store.set({ selection: [] });
      else if (clicked || marked) closeCard();
      else setLarge(null);
    },
  };
  const onFlights: Shortcuts = {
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
    g: () => {
      const last = viewer.store.get().selection.at(-1);
      if (last !== undefined) viewer.flyToFlight(last);
    },
    l: () => {
      if (labels.set === null) return showLabels();
      if (viewer.store.get().selection.length === 0) return inform('Select a flight to label it.');
      flushSync(() => setBare(false));
      goToLabels();
    },
    t: () => viewer.store.set({ showTracks: !viewer.store.get().showTracks }),
  };
  useShortcuts({ ...(place && onMap), ...(current && onFlights), '?': () => setHelp(true) });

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
      <LabelsProvider value={labels}>
        <SourcesContext value={sources.all}>
          <LargeViewContext value={largeView}>
            <TopBar
              datasets={recordings}
              current={current}
              hasMenu={place !== null || places.problem !== null}
              sidebar={sidebar && !bare}
              onSidebar={() => {
                setSidebar(!sidebar || bare);
                setBare(false);
              }}
              onOpen={open}
              onExplore={places.explore}
              onHelp={() => setHelp(true)}
              onNotice={inform}
              onImport={onImport}
              importing={process.state.job?.progress ?? null}
              onDownload={onDownload}
              downloads={download.state.jobs}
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
                onNotice={inform}
                aeroWork={aeroWork}
                onAddAero={onAddAero}
              />
            )}
            {place === 'airspace' && sidebar && !bare && (
              <AirspaceSidebar work={aeroWork} onAddFile={onAddAero} />
            )}
            <main className="stage" data-details={hasSelection && !bare}>
              {place && !bare && !drawing && <HoverLabel current={current} map={map} />}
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
                {waiting && !seesDownload && (
                  <NoticeBox kind="note">
                    <SignIn {...waiting.signIn!} />{' '}
                    <button type="button" className="quiet" onClick={() => download.cancel(waiting.id)}>
                      Cancel the download
                    </button>
                  </NoticeBox>
                )}
                {look.answer && <StyleProblems answer={look.answer} flights={current?.flights ?? null} />}
                <UnsavedLabels />
                <NoticeList notices={notices} />
              </div>
              <Foot current={current} bare={bare} drawing={drawing} look={look} hasCard={hasCard} />
              {hasCard && (
                <MapCard
                  click={clicked}
                  onShow={(shows) => setClicked(clicked && { ...clicked, shows })}
                  onClose={closeCard}
                />
              )}
              {current && hasSelection && !bare && (
                <Details current={current} onNotice={inform} onLabels={showLabels} />
              )}
              {current && !bare && <Drawer />}
              {place === 'airspace' && !bare && !hasCard && (roomy || !sidebar) && (
                <NoAirspaces
                  work={aeroWork}
                  canAddFile={onAddAero !== null}
                  onOpenPanel={sidebar ? null : () => setSidebar(true)}
                />
              )}
              {!place && (
                <Start
                  places={places}
                  settings={settings}
                  onImport={() => add('files')}
                  onDownload={onDownload}
                />
              )}
            </main>
            {current && !bare && <Timeline />}
            {opening && <Reserved opening={opening} />}
            <Help
              place={place}
              canImport={onImport !== null}
              canDownload={sources.all.length > 0}
              open={help}
              onClose={() => setHelp(false)}
            />
            <AddDialog open={adding} onClose={() => setAdding(false)} add={addAero} />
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
              way={way}
              onWay={setWay}
              process={process}
              noFiles={settings.enabled ? null : (settings.reason ?? 'This server cannot import files.')}
              download={download}
              sources={sources}
              datasets={recordings.map(({ id }) => id)}
            />
          </LargeViewContext>
        </SourcesContext>
      </LabelsProvider>
    </LookContext>
  );
}
