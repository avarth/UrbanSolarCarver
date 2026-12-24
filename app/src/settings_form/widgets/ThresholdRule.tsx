// The threshold setting (UX 5.5, 7). In time-based mode it is Shade allowed per voxel, a cutoff in m²·h. In the weighted modes it is the
// Carving rule, which is not chosen here: the field names it, or gives the cutoff a config holds.
import { messages } from "../../messages";
import { formattedNumber, withUnit } from "../../format_numbers";
import { NumberInput, type ControlProps } from "./NumberInput";

/** The engine's ThresholdSpec as the config stores it. */
export interface ThresholdSpec {
  method: "performance_kept" | "cutoff" | "view_kept" | "view_from_height";
  value?: number | null;
}

/**
 * The method of a carving rule as a config holds it: the rule's object, its name alone, or a number, which is a score cutoff. Null when
 * no rule is stored, so the criterion carves by its mode's own setting.
 */
export function storedRuleMethodOf(stored: unknown): string | null {
  if (stored === null || stored === undefined) return null;
  if (typeof stored === "number") return "cutoff";
  if (typeof stored === "string") return stored;
  const method = (stored as { method?: unknown }).method;
  return typeof method === "string" ? method : null;
}

interface ThresholdRuleProps extends ControlProps {
  value: ThresholdSpec | null;
  /** The rule of the mode when the threshold is unset, as the form names it. */
  defaultRule: string;
  /** Time-based: the threshold is the shading a voxel may cause, so only the cutoff value is asked for. */
  isShadowTolerated: boolean;
  unit: string;
  onThreshold: (value: ThresholdSpec | null) => void;
}

export function ThresholdRule({ value, defaultRule, isShadowTolerated, unit, onThreshold, inputId, invalid, describedBy, disabled, onRefusedInput }: ThresholdRuleProps) {
  const cutoffValue = value?.method === "cutoff" ? (value.value ?? null) : null;
  if (isShadowTolerated) {
    // Unset, the engine applies a cutoff of 0 to time-based scores.
    return (
      <div className="setting-control">
        <NumberInput id={inputId} value={cutoffValue ?? 0} mayBeEmpty minimum={0} invalid={invalid} describedBy={describedBy} disabled={disabled}
                     onValue={(cutoff) => onThreshold(cutoff === null ? null : { method: "cutoff", value: cutoff })} onRefused={onRefusedInput} />
        <span className="setting-unit">{unit}</span>
      </div>
    );
  }
  const ruleName = cutoffValue !== null ? messages.cutoffSummary(withUnit(formattedNumber(cutoffValue), unit))
    : value?.method === "view_kept" ? messages.carvingRuleChoices.view_kept : defaultRule;
  return (
    <div className="setting-control">
      <output id={inputId}>{ruleName}</output>
    </div>
  );
}
