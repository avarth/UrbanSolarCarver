// What the carving of a weighted criterion gives (the run summary's performance block), shown under the score histogram: what reaches the
// test surfaces and the volume left, each with what it is a share of, then both against the carve amount in a chart.
import type { PerformanceSummary } from "../api_client/client";
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { Subheading } from "../settings_form/Subheading";
import { PerformanceChart } from "./PerformanceChart";
import "../theme/panels.css";

const words = messages.performanceResults;

interface PerformanceResultsProps {
  performance: PerformanceSummary;
  /** The criterion is the first of the chain: no earlier one left it less than the maximum volume. */
  first: boolean;
  /** The criterion is the last of the chain: no later one removes more volume. */
  last: boolean;
  /** The carve amount (0 to 1) of the cutoff previewed on the histogram, marked on the chart; null without one. */
  previewCarveAmount: number | null;
  /** The measure as Simulate names it, for the help of Performance; absent or null while the names are not read yet. */
  metricName?: string | null;
}

const shareText = (share: number) => formatNumber(share * 100, "%", 1);

export function PerformanceResults({ performance, first, last, previewCarveAmount, metricName = null }: PerformanceResultsProps) {
  return (
    <div className="performance-results">
      <Subheading className="performance-heading">{words.heading}</Subheading>
      <div className="performance-row">
        <span>{words.performance}</span>
        <span className="performance-row-figure">{shareText(performance.performance)}</span>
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
      </div>
      {performance.curve !== null && <PerformanceChart curve={performance.curve} previewCarveAmount={previewCarveAmount} />}
    </div>
  );
}
