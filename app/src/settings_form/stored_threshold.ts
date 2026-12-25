// The carving rule a criterion stores in its threshold setting, read the one way the engine reads it (pydantic_schemas.py,
// _normalize_threshold) whatever its spelling. The app writes the rule's mapping ({ method, value }). A config written by hand may hold a
// bare number, which is a score cutoff, or a rule's name alone, which is that rule with the value of its own setting. Every part of the
// app that shows the rule (the carving step, its summary, the fields of Settings) reads it here, so one spelling cannot read as one rule
// in one place and as another in the next.

/** The engine's ThresholdSpec as the app writes it. */
export interface ThresholdSpec {
  method: "performance_kept" | "cutoff" | "view_kept" | "view_from_height";
  value?: number | null;
}

/** A stored carving rule, whatever its spelling was. */
export interface StoredThreshold {
  /** The rule's name as the config holds it: one of ThresholdSpec's, or one the engine refuses (a rule that was removed). */
  method: string;
  /** The rule's own value (a cutoff, a share, a height); null when it gives none and the value of its setting applies. */
  value: number | null;
}

/**
 * The carving rule stored in a threshold setting: the rule's mapping, a number, which is a score cutoff, or the rule's name alone, read as
 * the engine reads it (whatever its case, without the spaces around it). Null when no rule is stored, so the criterion carves by its
 * mode's own setting, and for a value that names no rule.
 */
export function storedThresholdOf(stored: unknown): StoredThreshold | null {
  if (stored === null || stored === undefined) return null;
  if (typeof stored === "number") return { method: "cutoff", value: stored };
  if (typeof stored === "string") return { method: stored.trim().toLowerCase(), value: null };
  const { method, value } = stored as { method?: unknown; value?: unknown };
  if (typeof method !== "string") return null;
  return { method, value: typeof value === "number" ? value : null };
}
