// A table of figures on a result card: a row per case or orientation with the mean, the decrease against the empty site and, with a
// target, the share of points at or above it. A column without a figure in any row is left out.
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { viewPercent } from "./view_study_words";

export interface FiguresRow {
  name: string;
  mean: number;
  /** The share of points (0 to 1) at or above the target; null without one. */
  shareAtTarget: number | null;
  /** The decrease (0 to 1) of the mean against the empty site; null for a row that is not compared. */
  lost?: number | null;
}

interface FiguresTableProps {
  /** The heading of the first column. */
  title: string;
  label: string;
  rows: FiguresRow[];
  /** The unit of the mean, in its heading; absent: each figure has its own. */
  unit?: string;
  format: (value: number) => string;
}

export function FiguresTable({ title, label, rows, unit, format }: FiguresTableProps) {
  const withDecrease = rows.some((row) => row.lost != null);
  const withTarget = rows.some((row) => row.shareAtTarget !== null);
  return (
    <table className="result-card-facings" aria-label={label}>
      <thead>
        <tr>
          <th scope="col">{title}</th>
          <th scope="col">{unit === undefined ? messages.viewColumns.mean : messages.resultMeanIn(unit)}</th>
          {withDecrease && <th scope="col">{messages.viewColumns.lost}</th>}
          {withTarget && <th scope="col">{messages.viewColumns.atTarget}</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.name}>
            <th scope="row">{row.name}</th>
            <td>{format(row.mean)}</td>
            {withDecrease && <td>{row.lost == null ? "" : formatNumber(row.lost * 100, messages.units.percent, 1)}</td>}
            {withTarget && <td>{row.shareAtTarget === null ? "" : viewPercent(row.shareAtTarget * 100)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
