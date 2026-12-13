// The Base image and Distant features sections of Inputs (design/workspace-modes.md, "Inputs"): what the project has, and a button
// that opens the panel where it is edited, the view toolbar's Base image panel or the painting pane of the distant features. Neither
// section edits anything itself: the panels stay where they are, over the view, in every mode. The first line of each has an (i) that
// says what the input is.
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";

interface BaseImageSectionProps {
  /** The base image's file name; null without one. */
  fileName: string | null;
  onOpenPanel: () => void;
}

export function BaseImageSection({ fileName, onOpenPanel }: BaseImageSectionProps) {
  return (
    <div className="inputs-door">
      <div className="inputs-door-head">
        <p className="inputs-door-line">{fileName ?? messages.baseImageNone}</p>
        <SettingTooltip settingLabel={messages.baseImageTitle} help={messages.baseImageHint} />
      </div>
      <button type="button" className="secondary-button" onClick={onOpenPanel}>{messages.openBaseImagePanel}</button>
    </div>
  );
}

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
