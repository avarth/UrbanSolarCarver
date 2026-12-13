// The Distant features section of Inputs (design/workspace-modes.md, "Inputs"): what the project has, and a button that opens the
// painting pane of the distant features. The first line has an (i) that says what the input is.
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";

interface DistantFeaturesSectionProps {
  features: readonly { id: number; name: string }[];
  /** Opens the painting pane (the criterion editor's Draw features does the same). */
  onDraw: () => void;
}

export function DistantFeaturesSection({ features, onDraw }: DistantFeaturesSectionProps) {
  return (
    <div className="inputs-door">
      <div className="inputs-door-head">
        <p className="inputs-door-line">{features.length === 0 ? messages.distantFeaturesNone : messages.featureCount(features.length)}</p>
        <SettingTooltip settingLabel={messages.viewFeaturesTitle} help={messages.distantFeaturesHelp} />
      </div>
      {features.length > 0 && (
        <ul className="inputs-door-list">
          {features.map((feature) => <li key={feature.id}>{feature.name}</li>)}
        </ul>
      )}
      <button type="button" className="secondary-button" onClick={onDraw}>{messages.viewFeaturePicks.draw}</button>
    </div>
  );
}
