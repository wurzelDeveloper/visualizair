import { useContext, useEffect, useRef, useState } from 'react';
import type { AnalysisResult, ChartSpec } from '@visualizair/sdk';
import { LookContext, useServices, useSize } from '../hooks';
import { chartRows, isSinglePlot, prepareSpec, wantedTables } from './chartSpec';
import { chartConfig } from './chartLook';
import { ChartActions, type Picture } from './Exports';
import type { DrawnChart } from './vega';

interface ChartProps {
  result: AnalysisResult;
  index: number;
  /** Takes the height of its surroundings instead of its own. */
  large?: boolean;
}

/** One chart of a result. A mistake in its specification is shown in its place and stays there. */
export function Chart({ result, index, large = false }: ChartProps) {
  const chart = result.info.charts[index]!;
  return chart.kind === 'image' ? (
    <ImageChart result={result} index={index} title={chart.title} />
  ) : (
    <VegaChart result={result} chart={chart} index={index} large={large} />
  );
}

function ImageChart({ result, index, title }: Omit<ChartProps, 'large'> & { title: string }) {
  const { downloads } = useServices();
  return (
    <img
      className="chart-image"
      src={downloads.chart(result.info.id, index)}
      alt={title || `Chart ${index + 1} of ${result.info.title}`}
    />
  );
}

type VegaProps = Required<Pick<ChartProps, 'result' | 'index' | 'large'>> & {
  chart: ChartSpec & { kind: 'vega-lite' };
};

interface Drawn {
  chart: DrawnChart;
  picture: Picture;
}

/** Smaller changes of the width come from scroll bars. */
const SAME_WIDTH = 2;
const LEAST_HEIGHT = 160;

function VegaChart({ result, chart, index, large }: VegaProps) {
  const { viewer } = useServices();
  const look = useContext(LookContext);
  const box = useRef<HTMLDivElement>(null);
  const place = useRef<HTMLDivElement>(null);
  const [width, height] = useSize(box);
  const hasWidth = width > 0;
  const [drawn, setDrawn] = useState<Drawn | null>(null);
  const [isEmpty, setIsEmpty] = useState(false);
  const [mistake, setMistake] = useState<string | null>(null);

  useEffect(() => {
    if (!hasWidth || !viewer.style) return;
    const style = viewer.style[viewer.mode];
    const controller = new AbortController();
    const { signal } = controller;
    // Its own element: two versions of a chart can be on their way at the same time.
    const element = document.createElement('div');
    let made: DrawnChart | null = null;
    const show = (chart: Drawn | null) => {
      place.current!.replaceChildren(...(chart ? [element] : []));
      setDrawn(chart);
      setIsEmpty(chart === null);
      setMistake(null);
    };
    const draw = async () => {
      const names = wantedTables(
        chart.spec,
        result.info.tables.map((table) => table.name),
      );
      const [{ drawChart, chartPicture }, ...tables] = await Promise.all([
        import('./vega'),
        ...names.map((name) => result.table(name)),
      ]);
      const rows = new Map(tables.map((table) => [table.info.name, chartRows(table)]));
      if (signal.aborted) return;
      const amount = tables.reduce((sum, table) => sum + table.numRows, 0);
      // Axes with invented numbers would look like a finding.
      if (tables.length > 0 && amount === 0) return show(null);
      const { clientWidth, clientHeight } = box.current!;
      const room = large ? Math.max(LEAST_HEIGHT, clientHeight - 4) : undefined;
      const spec = prepareSpec(chart.spec, rows, clientWidth, room);
      const { fontFamily } = getComputedStyle(document.body);
      const config = chartConfig(style, fontFamily);
      made = await drawChart(element, spec, config, amount);
      if (signal.aborted) return made.end();
      // Only now, so that the old chart stays until the new one is there.
      const paper = chartConfig(viewer.style!.light, fontFamily);
      show({
        chart: made,
        picture: (format, note) => chartPicture(spec, paper, format, note, fontFamily),
      });
    };
    draw().catch((error: unknown) => {
      if (signal.aborted) return;
      place.current?.replaceChildren();
      setDrawn(null);
      setIsEmpty(false);
      setMistake(error instanceof Error ? error.message : String(error));
    });
    return () => {
      controller.abort();
      made?.end();
    };
    // The width alone needs no new chart, see below.
  }, [result, chart, look, viewer, hasWidth, large, large && height]);

  const drawnWidth = useRef(0);
  useEffect(() => {
    if (!drawn || chart.spec.width !== undefined || !isSinglePlot(chart.spec)) return;
    if (Math.abs(width - drawnWidth.current) < SAME_WIDTH) return;
    drawnWidth.current = width;
    drawn.chart.resize(width);
  }, [drawn, width, chart]);

  return (
    <div className={large ? 'chart large' : 'chart'}>
      <div ref={box} className="chart-place">
        <div ref={place} />
        {isEmpty && <p className="hint">Nothing to draw: the analysis found nothing for these filters.</p>}
        {!drawn && !mistake && !isEmpty && <p className="hint">Drawing the chart…</p>}
        {mistake && (
          <p className="mistake" role="alert">
            This chart cannot be drawn. {mistake}
          </p>
        )}
      </div>
      {drawn && drawn.chart.empty.length > 0 && (
        <p className="mistake">
          A part of this chart is empty. There are no numbers in: {drawn.chart.empty.join(', ')}
        </p>
      )}
      {drawn && (
        <ChartActions picture={drawn.picture} name={`${result.info.title} ${chart.title || index + 1}`} />
      )}
    </div>
  );
}
