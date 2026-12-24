// What the carving of a weighted criterion gives (the run summary's performance block), shown under the number field of Performance to keep
// in the result block every kind of criterion has (ResultBlock): what reaches the test surfaces, with the share reached as the large figure
// and the share required under it, then the volume left; then one against the other in a chart, on which the setting can be moved.
import type { PerformanceSummary } from "../api_client/client";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { askedShareText, reachedShareText } from "./performance_curve";
import { PerformanceChart } from "./PerformanceChart";
import { blockShareText, ResultBlock, ResultRow, VolumeRow } from "./ResultBlock";
import type { VolumeFigures } from "./volume_figures";
import "../theme/panels.css";

const words = messages.performanceResults;

interface PerformanceResultsProps {
  performance: PerformanceSummary;
  /** The volume the carving leaves, from the run summary's voxel counts; null while they are not known, and the row is left out. */
  volume: VolumeFigures | null;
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

/**
 * What is said under the share reached: the share required and, where there is one to say, how the carving met it. Null for a carving
 * that was asked no share (a cutoff from the config).
 */
function requiredNote(performance: PerformanceSummary): string | null {
  if (performance.asked == null) return null;
  const required = askedShareText(performance.asked);
  if (performance.outcome === "already_there") return words.requiredAlreadyThere(required);
  return performance.outcome === "not_reached" ? words.requiredNotReached(required) : words.required(required);
}

export function PerformanceResults({ performance, volume, first, last, previewShare, previewFiguresHold, chartDisabled, onMove, onRelease, metricName = null }: PerformanceResultsProps) {
  const required = requiredNote(performance);
  const beforeCarving = words.beforeCarving(blockShareText(performance.performance_before));
  return (
    <div className="performance-results">
      <ResultBlock>
        <ResultRow name={words.performance} figure={reachedShareText(performance)} notes={required === null ? [beforeCarving] : [required, beforeCarving]}
                   help={<SettingTooltip settingLabel={words.performance} help={words.performanceHelp(metricName, last)} />} />
        {volume !== null && <VolumeRow figures={volume} first={first} />}
      </ResultBlock>
      <PerformanceChart performance={performance} previewShare={previewShare} previewFiguresHold={previewFiguresHold} disabled={chartDisabled} onMove={onMove} onRelease={onRelease} />
    </div>
  );
}
