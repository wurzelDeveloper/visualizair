import { useMemo, useState } from 'react';
import { valueText, type ResultTable, type ShownResult } from '@visualizair/sdk';
import { useStateKey, useViewer } from '../hooks';
import { VirtualTable, type SortOrder } from '../ui/VirtualTable';
import { cellText, hasPlaces, shownColumns, sortedRows, tableColumns } from './tableData';

/** One table of a result. Choosing a row shows its flights or its place on the map. */
export function ResultGrid({ shown, table }: { shown: ShownResult; table: ResultTable }) {
  const { analysis, chosen, layers } = shown;
  const viewer = useViewer();
  const [order, setOrder] = useState<SortOrder | null>(null);
  const filter = useStateKey('filter');
  const columns = useMemo(() => tableColumns(table), [table]);
  const texts = useMemo(
    () => new Map(shownColumns(table).map((column) => [column.name, cellText(table, column)])),
    [table],
  );
  const rows = useMemo(() => sortedRows(table, order), [table, order]);
  const { info } = table;
  // Told by the filter itself: it can also come from the map, from the large table or from a saved view.
  const { flights } = filter;
  const on = info.flights && info.columns.find(({ name }) => name === info.flights!.on);
  const isChosen = (position: number) =>
    on
      ? flights?.from === analysis &&
        flights.label.startsWith(`${valueText(table.get(on.name, rows[position]!), on)}: `)
      : chosen?.table === info.name && chosen.row === rows[position];
  return (
    <VirtualTable
      label={info.title}
      columns={columns}
      rows={rows.length}
      cell={(key, position) => texts.get(key)!(rows[position]!)}
      order={order}
      onOrder={setOrder}
      isSelected={isChosen}
      onChoose={
        info.flights || hasPlaces(layers, info.name)
          ? (position) => void viewer.analyses.chooseRow(analysis, info.name, rows[position]!)
          : undefined
      }
      empty="The analysis found nothing for these filters."
    />
  );
}
