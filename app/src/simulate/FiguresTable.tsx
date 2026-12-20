// A table of figures on a result card: a row per case or orientation with the mean, the lowest 10 %, the decrease against another case
// and, with a target, the share of points at or above it. A column without a figure in any row is left out.
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { viewPercent } from "./view_study_words";

export interface FiguresRow {
  name: string;
  mean: number;
  lowestTenth: number;
  /** The share of points (0 to 1) at or above the target; null without one. */
  shareAtTarget: number | null;
  /** The decrease (0 to 1) of the mean against what the row is compared with; null for a row that is not compared. */
  lost?: number | null;
}

interface FiguresTableProps {
  /** The heading of the first column. */
  title: string;
  label: string;
  rows: FiguresRow[];
  /** A value as the table writes it, with its unit when the card does not say it once for all of them. */
  format: (value: number) => string;
  /** The heading of the decrease, and what its (i) says. */
  decrease?: { title: string; help: string };
}

export function FiguresTable({ title, label, rows, format, decrease }: FiguresTableProps) {
  const withDecrease = decrease !== undefined && rows.some((row) => row.lost != null);
  const withTarget = rows.some((row) => row.shareAtTarget !== null);
  return (
    <table className="result-card-facings" aria-label={label}>
      <thead>
        <tr>
          <th scope="col">{title}</th>
          <th scope="col">{messages.viewColumns.mean}</th>
          <th scope="col">{messages.viewColumns.lowestTenth}</th>
          {withDecrease && <th scope="col" className="figures-table-decrease">{decrease.title}<SettingTooltip settingLabel={decrease.title} help={decrease.help} /></th>}
          {withTarget && <th scope="col">{messages.viewColumns.atTarget}</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.name}>
            <th scope="row">{row.name}</th>
            <td>{format(row.mean)}</td>
            <td>{format(row.lowestTenth)}</td>
            {withDecrease && <td>{row.lost == null ? "" : formatNumber(row.lost * 100, messages.units.percent, 1)}</td>}
            {withTarget && <td>{row.shareAtTarget === null ? "" : viewPercent(row.shareAtTarget * 100)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
