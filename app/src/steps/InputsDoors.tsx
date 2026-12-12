// The Base image and Distant features sections of Inputs (design/workspace-modes.md, "Inputs"): what the project has, and a button
// that opens the panel where it is edited, the view toolbar's Base image panel or the painting pane of the distant features. Neither
// section edits anything itself: the panels stay where they are, over the view, in every mode.
import { messages } from "../messages";

interface BaseImageSectionProps {
  /** The base image's file name; null without one. */
  fileName: string | null;
  onOpenPanel: () => void;
}

export function BaseImageSection({ fileName, onOpenPanel }: BaseImageSectionProps) {
  return (
    <div className="inputs-door">
      <p className="inputs-door-line">{fileName ?? messages.baseImageNone}</p>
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
      {features.length === 0 ? <p className="inputs-door-line">{messages.distantFeaturesNone}</p> : (
        <ul className="inputs-door-list">
          {features.map((feature) => <li key={feature.id}>{feature.name}</li>)}
        </ul>
      )}
      <button type="button" className="secondary-button" onClick={onDraw}>{messages.viewFeaturePicks.draw}</button>
    </div>
  );
}
