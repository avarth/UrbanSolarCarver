// What the carving of a weighted criterion gives (the run summary's performance block), shown under the number field of Performance to keep:
// what reaches the test surfaces, as asked and as reached, and the volume left, each with what it is a share of; then one against the other
// in a chart, on which the setting can be moved.
import type { PerformanceSummary } from "../api_client/client";
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { Subheading } from "../settings_form/Subheading";
import { askedShareText, percentOf } from "./performance_curve";
import { PerformanceChart } from "./PerformanceChart";
import "../theme/panels.css";

const words = messages.performanceResults;

interface PerformanceResultsProps {
  performance: PerformanceSummary;
  /** The criterion is the first of the chain: no earlier one left it less than the maximum volume. */
  first: boolean;
  /** The criterion is the last of the chain: no later one removes more volume. */
  last: boolean;
  /** The share (0 to 1) of a setting not carved yet, shown on the chart; null: the setting is the last carving's. */
  previewShare: number | null;
  /** The curve holds for a preview, so the chart may give its figures. */
  previewFiguresHold: boolean;
  /** The setting cannot be moved on the chart now. */
  chartDisabled: boolean;
  /** The setting is moved on the chart, and let go: the share (0 to 1) it stands at. */
  onMove: (share: number) => void;
  onRelease: (share: number) => void;
  /** The measure as Simulate names it, for the help of Performance; absent or null while the names are not read yet. */
  metricName?: string | null;
}

const shareText = (share: number) => formatNumber(share * 100, messages.units.percent, 1);

/** The share a cut gives at most, with one decimal, or as many more as it takes to read below the share *asked* that it does not reach. */
function shareTextBelow(asked: number, share: number): string {
  const percent = share * 100, askedPercent = percentOf(asked);
  let decimals = 1;
  while (percent < askedPercent && Number(percent.toFixed(decimals)) >= askedPercent) decimals += 1;
  return formatNumber(percent, messages.units.percent, decimals);
}

/** What is said beside the share asked: the share reached, that it was there already, or that no cut reaches it. */
function reachedText(asked: number, { performance, outcome }: PerformanceSummary): string {
  if (outcome === "not_reached") return words.mostACutGives(shareTextBelow(asked, performance));
  return outcome === "already_there" ? words.alreadyThere(shareText(performance)) : words.reached(shareText(performance));
}

export function PerformanceResults({ performance, first, last, previewShare, previewFiguresHold, chartDisabled, onMove, onRelease, metricName = null }: PerformanceResultsProps) {
  // A carving at a cutoff from the config, or from an earlier version, was asked no share: the share reached stands alone.
  const asked = performance.asked ?? null;
  const slopeLimitText = shareText(performance.slope_limit_volume ?? 0);
  return (
    <div className="performance-results">
      <Subheading className="performance-heading">{words.heading}</Subheading>
      <div className="performance-row">
        <span>{words.performance}</span>
        <span className="performance-row-figure">{asked === null ? shareText(performance.performance) : askedShareText(asked)}</span>
        {asked !== null && <span className="performance-row-asked">{reachedText(asked, performance)}</span>}
        <span className="performance-row-note">{words.ofEmptySite(shareText(performance.performance_before))}</span>
        {!last && <span className="performance-row-note">{words.laterCriteria}</span>}
        {/* Shown beside the name (its order in panels.css) */}
        <SettingTooltip settingLabel={words.performance} help={words.performanceHelp(metricName)} />
      </div>
      <div className="performance-row">
        <span>{words.volume}</span>
        <span className="performance-row-figure">{shareText(performance.volume)}</span>
        <span className="performance-row-note">
          {first ? words.ofMaximumVolume : words.ofMaximumVolumeAndReceived(shareText(performance.volume_of_received))}
        </span>
        {slopeLimitText !== shareText(0) && <span className="performance-row-note">{words.slopeLimitTook(slopeLimitText)}</span>}
      </div>
      <PerformanceChart performance={performance} previewShare={previewShare} previewFiguresHold={previewFiguresHold} disabled={chartDisabled} onMove={onMove} onRelease={onRelease} />
    </div>
  );
}
