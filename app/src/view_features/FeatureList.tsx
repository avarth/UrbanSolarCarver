// The list of the project's view features in the pane: each row a colour, the name and the number of squares, the active one
// marked, with a small mark after the name of a feature that blocks sun and sky; and the button that adds the next one.
import type { ViewFeatureJson } from "../api_client/client";
import { messages } from "../messages";
import "./view_features.css";

interface FeatureListProps {
  features: readonly ViewFeatureJson[];
  activeId: number | null;
  onSelect: (id: number) => void;
  onAdd: () => void;
  /** The list has not been read, or cannot be saved now: nothing can be added. */
  disabled: boolean;
  /** Why it cannot be saved now (a run is in progress), given as the title of Add feature; null otherwise. */
  disabledReason?: string | null;
}

export function FeatureList({ features, activeId, onSelect, onAdd, disabled, disabledReason = null }: FeatureListProps) {
  return (
    <div className="feature-list">
      {features.length === 0 ? (disabled ? null : <p className="feature-list-empty">{messages.noViewFeatures}</p>) : (
        <ul aria-label={messages.viewFeatureListLabel}>
          {features.map((feature) => {
            const squares = feature.squares?.length ?? 0;
            return (
              <li key={feature.id}>
                <button type="button" className="feature-row" data-feature-id={feature.id} aria-current={feature.id === activeId ? "true" : undefined}
                        aria-label={messages.viewFeatureRowLabel(feature.name, squares, feature.blocks_sun_and_sky)} onClick={() => onSelect(feature.id)}>
                  <span className="feature-swatch" style={{ background: feature.colour }} aria-hidden="true" />
                  <span className="feature-row-name">{feature.name}</span>
                  {feature.blocks_sun_and_sky && <span className="feature-row-obstacle" title={messages.blocksSunAndSky} aria-hidden="true">{"◐"}</span>}
                  <span className="feature-row-count" aria-hidden="true">{squares}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <button type="button" className="secondary-button feature-add" data-add-feature disabled={disabled}
              title={disabledReason ?? undefined} onClick={onAdd}>{messages.addViewFeature}</button>
    </div>
  );
}
