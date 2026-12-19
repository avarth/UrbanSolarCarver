// The details of the active view feature, under its row: where its squares are, the criteria that keep it in view, and the tick "Blocks sun
// and sky" with its note. While a run is in progress the tick is off and says why.
import type { ViewFeatureJson } from "../api_client/client";
import { listedWithAnd, messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { extentOf, type Square } from "../viewer/view_squares";
import { obstacleNote } from "./obstacle_note";
import "./view_features.css";

export function FeatureDetails({ feature, usedBy, onChange, disabledReason }: {
  feature: ViewFeatureJson; usedBy: readonly string[]; onChange: (feature: ViewFeatureJson) => void; disabledReason: string | null;
}) {
  const squares = (feature.squares ?? []) as Square[];
  const extent = extentOf(squares);
  const note = obstacleNote(squares);
  return (
    <div className="feature-details">
      <p className="feature-extent">
        {extent === null ? messages.viewFeatureNoSquares : messages.viewFeatureExtent(extent.bearing[0], extent.bearing[1], extent.altitude[0], extent.altitude[1])}
      </p>
      <p className="feature-used-by">{usedBy.length === 0 ? messages.viewFeatureUsedByNone : messages.viewFeatureUsedBy(listedWithAnd([...usedBy]))}</p>
      <div className="feature-obstacle">
        <label className="feature-obstacle-toggle" title={disabledReason ?? undefined}>
          <input type="checkbox" aria-label={messages.viewFeatureFieldLabel(messages.blocksSunAndSky, feature.name)} checked={feature.blocks_sun_and_sky ?? false}
                 disabled={disabledReason !== null} onChange={(event) => onChange({ ...feature, blocks_sun_and_sky: event.target.checked })} />
          <span>{messages.blocksSunAndSky}</span>
        </label>
        <SettingTooltip settingLabel={messages.blocksSunAndSky} help={messages.blocksSunAndSkyHint} />
      </div>
      {feature.blocks_sun_and_sky && note !== null && <p className="feature-obstacle-note">{note}</p>}
    </div>
  );
}
