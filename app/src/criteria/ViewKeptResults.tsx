// What a view criterion kept of the view (the run summary's view block), shown under the score histogram: the view kept with the share
// before this criterion carved, a table by region when there are two or more, one bar per height band of the test points (highest
// first, the share before carving marked on the bar), and folded the cells the regions were cut into.
import type { ViewCellsSummary, ViewKeptSummary } from "../api_client/client";
import { formatNumber, formatPercent, formattedNumber, groupedDigits, withUnit } from "../format_numbers";
import { messages } from "../messages";
import { Subheading } from "../settings_form/Subheading";
import { ViewCurveChart } from "./ViewCurveChart";
import "../theme/panels.css";

const words = messages.viewKeptResults;
const targetWords = { ...words, ...messages.viewKeptResultsOfTargets };

/** The words of a run: a run that looks at nearby landmarks says "the landmarks' surface" where one of features says "the view". */
const wordsOf = (view: ViewKeptSummary) => (view.looks_at === "targets" ? targetWords : words);

interface ViewKeptResultsProps {
  view: ViewKeptSummary;
  /** How the regions were cut into cells; null when the run reported none. */
  cells: ViewCellsSummary | null;
  /** The colour of a region in the criterion's settings; undefined for a region without one. */
  colourOfRegion: (name: string) => string | undefined;
}

/** A share (0 to 1) as a whole percent, or a dash when no test point has a view. */
const shareText = (share: number | null) => (share === null ? words.none : formatPercent(share * 100));

/** A share as the percent of a bar's track, to a hundredth. */
const trackPercent = (share: number) => `${Number((Math.min(Math.max(share, 0), 1) * 100).toFixed(2))}%`;

const degrees = (value: number) => withUnit(formattedNumber(value), words.degrees);

/**
 * What the rule counted (Whole view: every test point with a view at 0, those from the height up above it, out of all with a view) or the
 * share it asked against the share it reached (Share of the view); nothing for an older run.
 */
function RuleRow({ view }: { view: ViewKeptSummary }) {
  const { counted, curve } = view;
  const wording = wordsOf(view);
  if (counted != null) {
    const from = withUnit(formattedNumber(counted.from_m), wording.metres);
    const kept = counted.view_kept === null ? "" : formatPercent(counted.view_kept * 100);
    return (
      <p className="view-kept-rule-row">
        {counted.points === 0 || counted.view_kept === null ? wording.countedPointsNoView(from)
          : counted.from_m > 0 ? wording.countedPoints(from, groupedDigits(counted.points), groupedDigits(view.points_with_view), kept)
          : wording.allPoints(groupedDigits(view.points_with_view), kept)}
      </p>
    );
  }
  if (curve?.against === "view_kept") {
    const reached = view.view_kept === null ? wording.none : formatNumber(view.view_kept * 100, "%", 1);
    return <p className="view-kept-rule-row">{wording.askedAndReached(formatPercent(curve.chosen * 100), reached)}</p>;
  }
  return null;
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

export function ViewKeptResults({ view, cells, colourOfRegion }: ViewKeptResultsProps) {
  return (
    <div className="view-kept-results">
      <div className="view-kept-headline">
        <span className="view-kept-pair view-kept-pair-main">
          <span className="view-kept-figure">{shareText(view.view_kept)}</span>
          <span className="view-kept-caption">{words.viewKept}</span>
        </span>
        <span className="view-kept-pair">
          <span className="view-kept-figure">{shareText(view.view_kept_start)}</span>
          <span className="view-kept-caption">{words.withMaximumVolume}</span>
        </span>
        <span className="view-kept-pair">
          <span className="view-kept-figure">{words.pointsOf(groupedDigits(view.points_without_view_left), groupedDigits(view.points_with_view))}</span>
          <span className="view-kept-caption">{words.pointsWithoutView}</span>
        </span>
      </div>
      <RuleRow view={view} />
      {view.curve != null && <ViewCurveChart curve={view.curve} ofTargets={view.looks_at === "targets"} />}
      {view.regions.length >= 2 && <RegionTable view={view} colourOfRegion={colourOfRegion} />}
      <HeightBands view={view} />
      {cells !== null && <CellDetails cells={cells} />}
    </div>
  );
}
