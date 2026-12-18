// The menu of Add study (simulate design, section 4): the criteria first, each as "Like <name>" (a study with its metric, period,
// mode settings and files), then the group Views with the two kinds of view study, then the group Sun and sky with its metrics, each with its unit and, when Envelope names the quantity otherwise, "In Envelope: <name>". A metric whose inputs are missing (the weather file, or the location
// for one that reads only the sun's position) is marked and described by the reason, and choosing it does nothing. It is shown only while open, under its anchor; the placement and the keyboard
// are those of the app's other menus (menu_popup.ts).
import { useId, type RefObject } from "react";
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

interface MenuItem {
  key: string;
  label: string;
  /** The name of the Envelope criterion that carves for this metric, when it differs from the metric's; null otherwise. */
  criterionLabel: string | null;
  unit: string | null;
  source: StudySource;
  available: boolean;
  /** What an unavailable item lacks: the location (a metric that reads only the sun's position) or the weather file. */
  lacks: "location" | "weather_file";
}

export function AddStudyMenu({ id, anchor, criteria, metrics, onChoose, onClose }: AddStudyMenuProps) {
  const { place, popup, onMenuKeyDown } = useMenuPopup(anchor, "start", { startOpen: true, onHide: onClose });
  const locationReasonId = useId();
  const weatherFileReasonId = useId();
  const ofCriteria = criteria.map((criterion): MenuItem => ({ key: `criterion-${criterion.id}`, label: messages.likeCriterion(criterion.name), criterionLabel: null, unit: null,
                                                source: { from_criterion: criterion.id }, available: true, lacks: "weather_file" }));
  const ofViews = (["surfaces", "building"] as const).map((from): MenuItem => ({ key: `view-${from}`, label: messages.addViewStudy[from], criterionLabel: null, unit: null,
                                                                                 source: { view_from: from }, available: true, lacks: "weather_file" }));
  const ofSunAndSky = metrics.filter((metric) => metric.group === "sun_sky").map((metric): MenuItem => ({ key: `metric-${metric.name}`, label: metric.label, criterionLabel: metric.criterion_label ?? null, unit: metric.unit, source: { metric: metric.name },
                                            available: metric.available, lacks: metric.sun_position_only ? "location" : "weather_file" }));
  const items = [...ofCriteria, ...ofViews, ...ofSunAndSky];
  const lacksLocation = items.some((item) => !item.available && item.lacks === "location");
  const lacksWeatherFile = items.some((item) => !item.available && item.lacks === "weather_file");
  const reasonIdOf = (item: MenuItem) => (item.available ? undefined : item.lacks === "location" ? locationReasonId : weatherFileReasonId);
  const entry = (item: MenuItem) => (
    <li key={item.key} role="none">
      <button type="button" role="menuitem" tabIndex={-1} aria-disabled={item.available ? undefined : true}
              aria-label={item.unit === null ? undefined : messages.metricOption(item.label, item.unit)} aria-describedby={reasonIdOf(item)} onClick={() => { if (item.available) onChoose(item.source); }}>
        <span className="add-study-menu-name">
          <span className="add-study-menu-label">{item.label}</span>
          {item.criterionLabel !== null && <span className="add-study-menu-criterion">{messages.metricCriterionName(item.criterionLabel)}</span>}
        </span>
        {item.unit !== null && <span className="add-study-menu-unit">{item.unit}</span>}
      </button>
    </li>
  );
  const group = (title: string, entries: MenuItem[]) => (entries.length === 0 ? null : (
    <li role="none">
      <p className="add-study-menu-heading" aria-hidden="true">{title}</p>
      <ul role="group" aria-label={title}>{entries.map(entry)}</ul>
    </li>
  ));
  return (
    <div ref={popup} className="action-menu-popup add-study-menu" style={place ?? undefined}>
      <ul id={id} role="menu" aria-label={messages.addStudyMenuTitle} onKeyDown={onMenuKeyDown}>
        {ofCriteria.map(entry)}
        {group(messages.addStudyGroups.view, ofViews)}
        {group(messages.addStudyGroups.sun_sky, ofSunAndSky)}
      </ul>
      {lacksLocation && <p id={locationReasonId} className="action-menu-reason">{messages.metricNeedsLocation}</p>}
      {lacksWeatherFile && <p id={weatherFileReasonId} className="action-menu-reason">{messages.metricNeedsWeatherFile}</p>}
    </div>
  );
}
