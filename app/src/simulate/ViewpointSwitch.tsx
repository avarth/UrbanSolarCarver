// Where a view study looks from, Standing person or Facade or window, and the choice to count the surfaces that do not suit it. Drawn in the
// study's settings and on its result card. The study's settings give it the project's
// *person*, for a tooltip with what each viewpoint is. Neither viewpoint is pressed until the user has picked one.
import { useId } from "react";
import { messages } from "../messages";
import { standingPersonLine } from "../common/standing_person_line";
import { settingView } from "../settings_form/presentation";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { VIEWPOINT_SETTING, VIEWPOINTS, type StandingPerson, type Viewpoint } from "../viewer/viewpoint";

export function ViewpointSwitch({ viewpoint, person, disabled, onChange }: { viewpoint: Viewpoint | null; person?: StandingPerson; disabled: boolean; onChange: (viewpoint: Viewpoint) => void }) {
  const labelId = useId();
  return (
    <div className="viewpoint-switch">
      <span className="viewpoint-switch-label">
        <span id={labelId}>{messages.viewpointLabel}</span>
        {person !== undefined && <SettingTooltip settingLabel={messages.viewpointLabel} help={settingView(VIEWPOINT_SETTING, "view").help} extraLine={standingPersonLine(person)} />}
      </span>
      <div className="segmented-switch" role="group" aria-labelledby={labelId}>
        {VIEWPOINTS.map((each) => (
          <button key={each} type="button" aria-pressed={viewpoint === each} disabled={disabled} title={messages.viewpointHints[each]}
                  onClick={() => { if (each !== viewpoint) onChange(each); }}>
            {messages.viewpoints[each]}
          </button>
        ))}
      </div>
    </div>
  );
}

/** The choice to include the surfaces that do not suit *viewpoint*: the steep ones for a person, the flat ones for a facade. */
export function IncludeUnsuitable({ viewpoint, included, disabled, onChange }: { viewpoint: Viewpoint; included: boolean; disabled: boolean; onChange: (included: boolean) => void }) {
  return (
    <label className="view-include">
      <input type="checkbox" checked={included} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
      {messages.viewIncludeUnsuitable[viewpoint]}
    </label>
  );
}
