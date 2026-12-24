// What a view criterion kept of the view (the run summary's view block), shown under its rule: in the result block every kind of criterion
// has (ResultBlock), the view kept as the large figure with what the rule required or counted, the share before this criterion carved
// and the test points left without a view, then the volume left; then the chart of the view and the volume along the rule's value, a
// table by region when there are two or more, one bar per height band of the test points (highest first, the share before carving
// marked on the bar), and folded the cells the regions were cut into.
import type { ViewCellsSummary, ViewKeptSummary } from "../api_client/client";
import { formatPercent, formattedNumber, groupedDigits, withUnit } from "../format_numbers";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { Subheading } from "../settings_form/Subheading";
import { askedShareText } from "./performance_curve";
import { blockShareText, ResultBlock, ResultRow, VolumeRow } from "./ResultBlock";
import { ViewCurveChart } from "./ViewCurveChart";
import type { VolumeFigures } from "./volume_figures";
import "../theme/panels.css";

const words = messages.viewKeptResults;
const targetWords = { ...words, ...messages.viewKeptResultsOfTargets };

/** The words of a run: a run that looks at view targets says "the view targets' surface" where one of features says "the view". */
const wordsOf = (view: ViewKeptSummary) => (view.looks_at === "targets" ? targetWords : words);

interface ViewKeptResultsProps {
  view: ViewKeptSummary;
  /** How the regions were cut into cells; null when the run reported none. */
  cells: ViewCellsSummary | null;
  /** The colour of a region in the criterion's settings; undefined for a region without one. */
  colourOfRegion: (name: string) => string | undefined;
  /** The volume the carving leaves, from the run summary's voxel counts; null while they are not known, and the row is left out. */
  volume: VolumeFigures | null;
  /** The criterion is the first of the chain: no earlier one left it less than the maximum volume. */
  first: boolean;
  /** The measure of the view as Simulate names it, for the help of View kept; absent or null without one. */
  metricName?: string | null;
}

/** A share (0 to 1) as a whole percent, or a dash when no test point has a view. */
const shareText = (share: number | null) => (share === null ? words.none : formatPercent(share * 100));

/** A share as the percent of a bar's track, to a hundredth. */
const trackPercent = (share: number) => `${Number((Math.min(Math.max(share, 0), 1) * 100).toFixed(2))}%`;

const degrees = (value: number) => withUnit(formattedNumber(value), words.degrees);

/**
 * What is said first under the view kept. Under Whole view: that the figure is of every test point with a view (counted from 0), or the
 * points counted from the height up, out of all with a view, and what they keep. Under Share of the view: the share required. Null for an
 * older run, which reports neither.
 */
function ruleNote(view: ViewKeptSummary): string | null {
  const { counted, curve } = view;
  const wording = wordsOf(view);
  if (counted != null) {
    const from = withUnit(formattedNumber(counted.from_m), wording.metres);
    if (counted.points === 0 || counted.view_kept === null) return wording.countedPointsNoView(from);
    if (counted.from_m > 0) {
      return wording.countedPoints(from, groupedDigits(counted.points), groupedDigits(view.points_with_view), formatPercent(counted.view_kept * 100));
    }
    return wording.ofAllPoints(groupedDigits(view.points_with_view));
  }
  if (curve?.against === "view_kept") return wording.required(askedShareText(curve.chosen));
  return null;
}

/** The notes under the view kept, in order: the rule's, the share before this criterion carved, the test points left without a view. */
function notesOf(view: ViewKeptSummary): string[] {
  const notes: string[] = [];
  const rule = ruleNote(view);
  if (rule !== null) notes.push(rule);
  if (view.view_kept_start !== null) notes.push(words.beforeCarving(blockShareText(view.view_kept_start)));
  notes.push(words.pointsWithoutView(groupedDigits(view.points_without_view_left), groupedDigits(view.points_with_view)));
  return notes;
}

function RegionTable({ view, colourOfRegion }: Pick<ViewKeptResultsProps, "view" | "colourOfRegion">) {
  const wording = wordsOf(view);
  return (
    <table className="view-kept-table view-kept-regions">
      <caption>{wording.byRegion}</caption>
      <thead>
        <tr>
          <th scope="col">{wording.regionColumn}</th>
          <th scope="col">{wording.keptColumn}</th>
          <th scope="col">{wording.beforeColumn}</th>
        </tr>
      </thead>
      <tbody>
        {view.regions.map((region) => {
          const colour = colourOfRegion(region.name);
          return (
            <tr key={region.name}>
              <th scope="row">
                <span className={colour === undefined ? "view-kept-swatch view-kept-swatch-none" : "view-kept-swatch"}
                      style={colour === undefined ? undefined : { background: colour }} aria-hidden="true" />
                {region.name}
              </th>
              <td>{shareText(region.view_kept)}</td>
              <td>{shareText(region.view_kept_start)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function HeightBands({ view }: { view: ViewKeptSummary }) {
  if (view.by_height.length === 0) return null;
  const bands = [...view.by_height].sort((a, b) => b.from_m - a.from_m);
  return (
    <div className="view-kept-heights">
      <Subheading className="view-kept-caption-title">{words.byHeight}</Subheading>
      <ul className="view-kept-bands">
        {bands.map((band) => {
          const label = words.band(formattedNumber(band.from_m), formattedNumber(band.to_m));
          return (
            <li key={band.from_m} className="view-kept-band">
              <span className="view-kept-band-label">{label}</span>
              {band.view_kept === null ? <span className="view-kept-bar view-kept-bar-empty" role="img" aria-label={`${label}: ${words.noView}`} /> : (
                <span className="view-kept-bar" role="img"
                      aria-label={words.bandBar(label, shareText(band.view_kept), shareText(band.view_kept_start))}>
                  <span className="view-kept-fill" style={{ width: trackPercent(band.view_kept) }} />
                  {band.view_kept_start !== null && <span className="view-kept-mark" style={{ left: trackPercent(band.view_kept_start) }} />}
                </span>
              )}
              <span className="view-kept-band-figure">{shareText(band.view_kept)}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function CellDetails({ cells }: { cells: ViewCellsSummary }) {
  return (
    <details className="view-kept-details">
      <summary>{words.details}</summary>
      <table className="view-kept-table">
        <tbody>
          <tr><th scope="row">{words.cells}</th><td>{groupedDigits(cells.cells)}</td></tr>
          <tr><th scope="row">{words.cellSize}</th><td>{degrees(cells.cell_deg)}</td></tr>
          {cells.cell_deg_wanted != null && <tr><th scope="row">{words.cellSizeWanted}</th><td>{degrees(cells.cell_deg_wanted)}</td></tr>}
        </tbody>
      </table>
      {cells.protect_hidden_views && <p className="view-kept-note">{words.existingBuildingsDoNotHide}</p>}
    </details>
  );
}

export function ViewKeptResults({ view, cells, colourOfRegion, volume, first, metricName = null }: ViewKeptResultsProps) {
  return (
    <div className="view-kept-results">
      <ResultBlock>
        <ResultRow name={words.viewKept} figure={view.view_kept === null ? words.none : blockShareText(view.view_kept)} notes={notesOf(view)}
                   help={<SettingTooltip settingLabel={words.viewKept} help={wordsOf(view).viewKeptHelp(metricName)} />} />
        {volume !== null && <VolumeRow figures={volume} first={first} />}
      </ResultBlock>
      {view.curve != null && <ViewCurveChart curve={view.curve} ofTargets={view.looks_at === "targets"} />}
      {view.regions.length >= 2 && <RegionTable view={view} colourOfRegion={colourOfRegion} />}
      <HeightBands view={view} />
      {cells !== null && <CellDetails cells={cells} />}
    </div>
  );
}
