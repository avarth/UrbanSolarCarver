// One group of settings in a step (UX 5.4 to 5.6): a small header, the essential settings, and the others folded under a
// link-styled button ("More carving settings"). A group without essential settings (the carving of the angle rule, which has no
// threshold) is one fold titled with the group name. A fold holding a setting with an error stays open, so the message is never
// hidden, and so does a fold holding the setting a link asks to focus (SettingToFocusContext), so the focus lands on its field. A step
// may draw a control of its own first in the fold (*foldLead*: a view criterion's height) and open the fold (*unfoldRequest*). Every
// field takes a row of its own, so a slider has the panel's width to be dragged along (the three massing sliders side
// by side were too narrow to set a value with), except the settings that name one row (the three of the location: short number
// fields), which share a row, with their messages under it.
import { useContext, useId, useState, type ReactNode } from "react";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { shownValue, type FormState } from "./form_state";
import type { SettingGroupView, SettingView } from "./presentation";
import { fieldErrorOf, SettingField, type SettingFieldExtras } from "./SettingField";
import { SettingToFocusContext } from "./setting_to_focus";
import { Subheading } from "./Subheading";
import "./settings_form.css";

interface SettingGroupProps {
  group: SettingGroupView;
  form: FormState;
  onChange: (values: Record<string, unknown>) => void;
  disabled?: boolean;
  /** What the step adds under some of the group's fields, by setting name. */
  fieldExtras?: Record<string, SettingFieldExtras>;
  /** While *disabled*, a field holding an error stays editable, so it can be fixed (Carving while the analysis is out of date). */
  fieldsWithErrorEditable?: boolean;
  /** Drawn first under the group's title: the weather file in Location (design/new-project-setup.md). */
  lead?: ReactNode;
  /** The group's title is left out (Develop, where the panel's few settings need no headings). */
  untitled?: boolean;
  /** The folded settings are shown after the essential ones, without their fold (a group already inside a fold of its own). */
  foldless?: boolean;
  /**
   * Drawn first in the fold, before its settings: the setting it sets (a link to it opens the fold) and whether it holds an error, which
   * keeps the fold open as a setting's does.
   */
  foldLead?: { content: ReactNode; setting: string; holdsAnError: boolean } | null;
  /** A new number opens the fold (the step's Change beside a setting in the fold); 0 asks for nothing. */
  unfoldRequest?: number;
}

/** The settings in the order drawn, with the neighbours that name the same row together; a setting without a row is alone. */
function inRows(views: SettingView[]): SettingView[][] {
  const rows: SettingView[][] = [];
  for (const view of views) {
    const previous = rows[rows.length - 1];
    if (view.row !== undefined && previous?.[0].row === view.row) previous.push(view);
    else rows.push([view]);
  }
  return rows;
}

export function SettingGroup({ group, form, onChange, disabled = false, fieldExtras = {}, fieldsWithErrorEditable = false, lead = null, untitled = false, foldless = false,
                               foldLead = null, unfoldRequest = 0 }: SettingGroupProps) {
  const disabledField = (view: SettingGroupView["essential"][number]) => disabled && !(fieldsWithErrorEditable && fieldErrorOf(form, view) !== undefined);
  const [unfoldedByUser, setUnfoldedByUser] = useState(false);
  // Opened in the same render, so the step can move the focus into the fold once it is drawn.
  useChangedDuringRender(unfoldRequest, () => { if (unfoldRequest > 0) setUnfoldedByUser(true); });
  const foldId = useId();
  const isShown = (view: SettingView) => view.shownWhenOn === undefined || shownValue(form, view.shownWhenOn) !== false;
  const folded = group.folded.filter(isShown);
  const foldHoldsAnError = folded.some((view) => fieldErrorOf(form, view) !== undefined) || (foldLead?.holdsAnError ?? false);
  // A link to a setting in the fold opens it in the render that asks, also when that render first draws the group (its section opens
  // for the link), as the criterion panel opens the section that holds it (usePanelSections).
  const settingToFocus = useContext(SettingToFocusContext);
  useChangedDuringRender(settingToFocus, () => {
    if (settingToFocus !== null && (folded.some((view) => view.name === settingToFocus.name) || foldLead?.setting === settingToFocus.name)) setUnfoldedByUser(true);
  }, { before: null });
  const unfolded = unfoldedByUser || foldHoldsAnError || foldless;
  const fieldOf = (view: SettingView) => <SettingField key={view.name} view={view} form={form} onChange={onChange} disabled={disabledField(view)} extras={fieldExtras[view.name]} />;
  return (
    <div className="setting-group">
      {group.essential.length > 0 && (
        <>
          {!untitled && <Subheading className="setting-group-title">{group.title}</Subheading>}
          <div className="setting-group-essential">
            {lead}
            {inRows(group.essential.filter(isShown)).map((views) => views[0].row === undefined ? fieldOf(views[0])
              : <div key={views[0].name} className="setting-row">{views.map(fieldOf)}</div>)}
          </div>
        </>
      )}
      {(folded.length > 0 || foldLead !== null) && (
        <>
          {!foldless && <button type="button" className="setting-fold" aria-expanded={unfolded} aria-controls={unfolded ? foldId : undefined} onClick={() => setUnfoldedByUser(!unfolded)}>
            {group.foldLabel}
          </button>}
          {unfolded && (
            <div id={foldId} className="setting-group-folded">
              {foldLead?.content}
              {folded.map(fieldOf)}
            </div>
          )}
        </>
      )}
    </div>
  );
}
