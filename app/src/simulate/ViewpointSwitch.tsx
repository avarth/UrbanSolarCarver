// Where a view study looks from, Standing person or Facade or window, and the choice to count the surfaces that do not suit it. Drawn in the
// study's settings and on its result card. Neither viewpoint is pressed until the user has picked one.
import { useId } from "react";
import { messages } from "../messages";
import { VIEWPOINTS, type Viewpoint } from "../viewer/viewpoint";

export function ViewpointSwitch({ viewpoint, disabled, onChange }: { viewpoint: Viewpoint | null; disabled: boolean; onChange: (viewpoint: Viewpoint) => void }) {
  const labelId = useId();
  return (
    <div className="viewpoint-switch">
      <span id={labelId}>{messages.viewpointLabel}</span>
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

export function IncludeUnsuitable({ included, disabled, onChange }: { included: boolean; disabled: boolean; onChange: (included: boolean) => void }) {
  return (
    <label className="view-include">
      <input type="checkbox" checked={included} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
      {messages.viewIncludeUnsuitable}
    </label>
  );
}
