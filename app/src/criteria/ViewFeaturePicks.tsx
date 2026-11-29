// A Views criterion's tick list of the project's view features: one tick per feature (its colour, name and number of squares, and the
// level its ground rule used in the last run when the results are current), the line that says when no picked feature has squares,
// and the button that opens the window where features are drawn. The features and what to do with a tick come from the workspace.
import { useId } from "react";
import type { ViewFeatureJson } from "../api_client/client";
import { formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";

export interface ViewFeaturePicksProps {
  features: readonly ViewFeatureJson[];
  /** Whether the project's features have been read; before that the list does not say there are none. */
  loaded: boolean;
  /** The ids the criterion picks. */
  picked: readonly number[];
  /** Saves the picks: the ids of the ticked features in the order of *features*. */
  onPick: (ids: number[]) => void;
  /** Opens the window where features are drawn. */
  onDraw: () => void;
  /** The ticks cannot be changed now (a run is in progress); the button still opens the window. */
  disabled: boolean;
  /** The level each feature's ground rule used in the last run (m), by feature name; absent: not shown. */
  levelsUsed?: Readonly<Record<string, number | null>>;
  /** One line under the list: why the last pick was refused, or that the features could not be read; absent: none. */
  problem?: string | null;
}

const squaresOf = (feature: ViewFeatureJson) => feature.squares?.length ?? 0;

/** A level as the engine writes a decimal: 0.0, 4.5. */
const levelText = (level: number) => withUnit(Number.isInteger(level) ? level.toFixed(1) : formattedNumber(level), messages.units.metres);

export function ViewFeaturePicks({ features, loaded, picked, onPick, onDraw, disabled, levelsUsed, problem = null }: ViewFeaturePicksProps) {
  const headingId = useId();
  const text = messages.viewFeaturePicks;
  const ticked = new Set(picked);
  const toggle = (id: number, on: boolean) => onPick(features.filter((feature) => (feature.id === id ? on : ticked.has(feature.id))).map((feature) => feature.id));
  const hasPainted = features.some((feature) => ticked.has(feature.id) && squaresOf(feature) > 0);
  return (
    <div className="view-feature-picks" data-setting="view_features" role="group" aria-labelledby={headingId}>
      <p id={headingId} className="setting-label view-feature-picks-heading">{text.heading}</p>
      {features.length === 0 ? (loaded && <p className="view-feature-picks-empty">{text.none}</p>) : (
        <ul className="view-feature-picks-list">
          {features.map((feature) => {
            const squares = squaresOf(feature);
            const level = levelsUsed?.[feature.name] ?? null;
            return (
              <li key={feature.id}>
                <label className="view-feature-pick">
                  <input type="checkbox" aria-label={text.tickLabel(feature.name)} checked={ticked.has(feature.id)} disabled={disabled}
                         onChange={(event) => toggle(feature.id, event.target.checked)} />
                  <span className="feature-swatch" style={{ background: feature.colour }} aria-hidden="true" />
                  <span className="view-feature-pick-name">{feature.name}</span>
                  <span className="view-feature-pick-detail">{squares === 0 ? text.nothingPainted : messages.viewFeatureSquareCount(squares)}</span>
                  {level !== null && <span className="view-feature-pick-detail">{text.levelUsed(levelText(level))}</span>}
                </label>
              </li>
            );
          })}
        </ul>
      )}
      {problem !== null && <p className="setting-error" role="alert">{problem}</p>}
      {features.length > 0 && !hasPainted && <p className="view-feature-picks-needs">{text.needsPainted}</p>}
      <button type="button" className="secondary-button view-feature-picks-draw" onClick={onDraw}>{text.draw}</button>
    </div>
  );
}
