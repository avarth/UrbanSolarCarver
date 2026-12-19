// The menu of Add study (design/view-study.md): a study of the sun, one of the sky, the two kinds of view study, and Same as a criterion,
// a fold with the criteria (a study with a criterion's metric, period, mode settings and files). What the study measures is chosen in its
// settings, which open once it is added: Sun and Sky start from the first metric whose inputs the project has. An entry without one is
// marked and described by what is missing, and choosing it does nothing. The menu is shown only while open, under its anchor; the
// placement and the keyboard are those of the app's other menus (menu_popup.ts).
import { useId, useState, type RefObject } from "react";
import type { CriterionEntry, MetricInfo, StudySource } from "../api_client/client";
import { messages } from "../messages";
import { useMenuPopup } from "../common/menu_popup";

interface AddStudyMenuProps {
  /** The menu's id, which the anchor names (aria-controls) while the menu is open. */
  id: string;
  /** The Add study button; a press on it is not a press elsewhere. */
  anchor: RefObject<HTMLElement | null>;
  criteria: CriterionEntry[];
  metrics: MetricInfo[];
  onChoose: (source: StudySource) => void;
  /** Told when the menu closes by itself (Escape, Tab, a press elsewhere, a scroll, a resize). */
  onClose: (focusedAnchor: boolean) => void;
}

export function AddStudyMenu({ id, anchor, criteria, metrics, onChoose, onClose }: AddStudyMenuProps) {
  const [criteriaShown, setCriteriaShown] = useState(false);
  const { place, popup, onMenuKeyDown } = useMenuPopup(anchor, "start", { startOpen: true, onHide: onClose, contents: criteriaShown });
  const reasonId = useId();
  const criteriaId = useId();
  const solar = (["sun", "sky"] as const).map((group) => ({ group, first: metrics.find((metric) => metric.group === group && metric.available) }));
  const lacking = solar.filter(({ first }) => first === undefined).map(({ group }) => group);
  const entry = (key: string, label: string, choose: (() => void) | null, hint?: string) => (
    <li key={key} role="none">
      <button type="button" role="menuitem" tabIndex={-1} aria-label={label} aria-disabled={choose === null ? true : undefined} aria-describedby={choose === null ? reasonId : hint === undefined ? undefined : `${reasonId}-${key}`}
              onClick={() => choose?.()}>
        <span className="add-study-menu-name">
          <span className="add-study-menu-label">{label}</span>
          {hint !== undefined && <span id={`${reasonId}-${key}`} className="add-study-menu-criterion">{hint}</span>}
        </span>
      </button>
    </li>
  );
  return (
    <div ref={popup} className="action-menu-popup add-study-menu" style={place ?? undefined}>
      <ul id={id} role="menu" aria-label={messages.addStudyMenuTitle} onKeyDown={onMenuKeyDown}>
        {solar.map(({ group, first }) => entry(group, messages.addSolarStudy[group], first === undefined ? null : () => onChoose({ metric: first.name }), messages.addSolarStudyHint[group]))}
        {(["surfaces", "building"] as const).map((from) => entry(from, messages.addViewStudy[from], () => onChoose({ view_from: from })))}
        {criteria.length > 0 && (
          <li role="none">
            <button type="button" role="menuitem" tabIndex={-1} aria-label={messages.sameAsCriterion} aria-expanded={criteriaShown} aria-controls={criteriaShown ? criteriaId : undefined}
                    onClick={() => setCriteriaShown(!criteriaShown)}>
              {messages.sameAsCriterion}
              <span aria-hidden="true">{criteriaShown ? "▾" : "▸"}</span>
            </button>
            {criteriaShown && (
              <ul id={criteriaId} role="group" aria-label={messages.sameAsCriterion}>
                {criteria.map((criterion) => entry(`criterion-${criterion.id}`, criterion.name, () => onChoose({ from_criterion: criterion.id })))}
              </ul>
            )}
          </li>
        )}
      </ul>
      {lacking.length > 0 && <p id={reasonId} className="action-menu-reason">{lacking.includes("sun") ? messages.metricNeedsLocation : messages.metricNeedsWeatherFile}</p>}
    </div>
  );
}
