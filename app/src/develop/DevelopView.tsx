// The Develop workspace (design/develop-workspace.md): the left panel, in steps as Envelope's (one open at a time, each with its mark and,
// while closed, its summary), with Build massing pinned under them:
// - Rules: FAR, coverage and height limit as plain numbers (each empty for no limit) and the plot area (the maximum volume's footprint
//   or a typed value); with drawn sites, the rules for all sites as one plot or for each site, and their area; then height or spread
//   in five steps and the keep side;
// - Massing: the floors (heights, grid module, permitted exceedance, stacking), open until the person folds them; then the massing
//   built: a status line and one table (what the rules permit, what the envelope holds alone and within the rules, the buildable
//   form, the extra within the envelope, the floors received, the floors cut by it), the sites' table with the block's totals and
//   what could be transferred (rules per site), the five steps of height or spread compared and the storeys (folded), the downloads.
import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { messages } from "../messages";
import { shownValue, type FormState } from "../settings_form/form_state";
import { settingsForStep, type SettingGroupView } from "../settings_form/presentation";
import { SettingGroup } from "../settings_form/SettingGroup";
import { SettingToFocusContext } from "../settings_form/setting_to_focus";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import type { PlatesFile } from "../steps/EnvelopeAndMassingStep";
import { formatNumber, formattedNumber } from "../format_numbers";
import type { StepMark } from "../stages";
import { StepAccordion, type AccordionStep } from "../workspace/StepAccordion";
import { developReportOfSettings, DEVELOP_UNITS, emptySitesNote, type Development, type DevelopUnit, type RowKind } from "./develop_figures";
import { BalanceView, FarMeterView, LimitTag, StepsChart, StoreyChart } from "./DevelopCharts";
import { secondsText } from "../common/RunProgress";
import { SiteRules, type SiteOfDevelop } from "./SiteRules";
import { entriesOfSharedRules, RULE_FIELDS, rulesScope, sharedRulesOf, type SiteRulesByName } from "./rules_scope";
import { SiteTransfer } from "./SiteTransfer";
import "./develop.css";

export type DevelopStepName = "rules" | "massing";

/** The setting groups (setting_presentation.json): the plot's and the form's in Rules, the floors' in Massing. */
const PLOT_GROUP = "Plot";
const FORM_GROUP = "Form";
const FLOORS_GROUP = "Floors";
/** The rows of the results table that carry the swatch of a colour of the view. */
const SWATCH_ROWS: readonly RowKind[] = ["form", "room", "received", "outside"];
/** The value of vertical vs spread at each of the five options, from the most vertical to the most spread (as the engine compares). */
const SHAPE_STEPS = [0, 0.25, 0.5, 0.75, 1] as const;
/** A build longer than this (s) is said beside Build massing, before the next one. */
export const SLOW_BUILD_SECONDS = 30;
/** The unit of Develop's floor areas, kept in this browser (a viewer's choice, not the project's). */
const UNIT_KEY = "usc.develop.unit";

export function storedDevelopUnit(): DevelopUnit {
  try {
    const stored = window.localStorage.getItem(UNIT_KEY);
    return DEVELOP_UNITS.includes(stored as DevelopUnit) ? (stored as DevelopUnit) : "share";
  } catch {
    return "share";
  }
}

export interface DevelopViewProps {
  form: FormState;
  onChange: (values: Record<string, unknown>) => void;
  /** Why the settings cannot be changed now (a run of the project); null when they can. */
  disabledReason: string | null;
  /** Build massing, with the reason it waits and the progress of its run. */
  buildButton: ReactNode;
  /** The massing built (plates.json); null while none is. */
  platesFile: (PlatesFile & { development?: Development }) | null;
  /** The massing was built from settings or a carving that changed since. */
  outOfDate: boolean;
  /** The drawn sites while the maximum volume comes from them; null for a mesh maximum volume (the plot area is its own setting). */
  sites: SiteOfDevelop[] | null;
  terrain: boolean;
  /** Sets vertical vs spread to a step of the five and builds the massing with it. */
  onPickStep: (allocation: number) => void;
  /** Why a build waits (a run, an analysis out of date); null when the massing can be built. */
  pickBlocker: string | null;
  /** Goes to the Outputs workspace, where the massing's files are (Files in Outputs, once it is built). */
  onGoToOutputs: () => void;
}

/** A column's name and, under it, its unit a line each; GFA says what it stands for in its tooltip. */
function ColumnHeader({ name, units }: { name: string; units: string[] }) {
  return (
    <th scope="col" title={name === "GFA" ? messages.grossFloorArea : undefined}>
      {name}{units.map((unit) => <span key={unit} className="develop-th-unit">{unit}</span>)}
    </th>
  );
}

export function DevelopView(props: DevelopViewProps) {
  const { form, platesFile, sites } = props;
  const perSite = sites !== null && shownValue(form, "rules_per_site") === true;
  const transfer = perSite && shownValue(form, "transfer_shortfall") === true;
  const siteRules = (shownValue(form, "site_rules") as SiteRulesByName | null) ?? null;
  const shared = sharedRulesOf((name) => shownValue(form, name));
  const scope = rulesScope(perSite, siteRules, shared);
  const lastTableRef = useRef<SiteRulesByName | null>(null);
  // With drawn sites the plot area is theirs; with rules per site each site's FAR, coverage and height limit are in its row
  const sharedRules = new Set<string>(RULE_FIELDS);
  // Vertical vs spread is picked among the five options the massing shows, not set before it
  const groups = settingsForStep("develop", form.mode, [], (name) => name !== "allocation" && !(sites !== null && name === "plot_area")
    && !(scope === "own" && sharedRules.has(name)));
  const numberOrNull = (name: string) => { const value = shownValue(form, name); return typeof value === "number" ? value : null; };
  // A shared rule applied to each site on its own also goes to the sites that keep an entry (rules_scope.ts)
  const changeRule = (values: Record<string, unknown>) => {
    const follows = scope === "each" && siteRules !== null && Object.keys(values).some((name) => sharedRules.has(name));
    props.onChange(follows ? { ...values, site_rules: entriesOfSharedRules(siteRules, { ...shared, ...values }) } : values);
  };
  const development = platesFile?.development;
  const fieldExtras = { plot_area: { footprintArea: development?.max_volume_footprint_m2 ?? null } };
  const disabled = props.disabledReason !== null;
  const groupsNamed = (...titles: string[]): SettingGroupView[] => groups.filter((group) => titles.includes(group.title));
  const groupView = (title: string) => groupsNamed(title).map((group) => (
    <SettingGroup key={group.title} group={group} form={form} onChange={title === PLOT_GROUP ? changeRule : props.onChange} disabled={disabled} fieldExtras={fieldExtras} untitled foldless />
  ));
  const hasError = (...titles: string[]) => groupsNamed(...titles).flatMap((group) => [...group.essential, ...group.folded])
    .some((view) => form.fieldErrors[view.name] !== undefined);

  // The massing step opens when a massing is built or loaded; the rules stay open while they are changed
  const [openStep, setOpenStep] = useState<DevelopStepName | null>(platesFile === null ? "rules" : "massing");
  const shownPlates = useRef(platesFile);
  useEffect(() => {
    if (platesFile !== null && platesFile !== shownPlates.current) setOpenStep("massing");
    shownPlates.current = platesFile;
  }, [platesFile]);
  // A link to one of these settings (a massing warning's Go to Grid module, a refused value's) opens the step that holds it, and
  // the floors' fold, in the render that asks, so the focus can land on its field (as SettingGroup opens its fold)
  const settingToFocus = useContext(SettingToFocusContext);
  const [floorsFolded, setFloorsFolded] = useState(false);
  useChangedDuringRender(settingToFocus, () => {
    if (settingToFocus === null) return;
    const group = groups.find(({ essential, folded }) => [...essential, ...folded].some((view) => view.name === settingToFocus.name));
    if (group === undefined) return;
    setOpenStep(group.title === PLOT_GROUP ? "rules" : "massing");
    if (group.title === FLOORS_GROUP) setFloorsFolded(false);
  }, { before: null });

  const [unit, setUnit] = useState<DevelopUnit>(storedDevelopUnit);
  const chooseUnit = (next: DevelopUnit) => {
    setUnit(next);
    try { window.localStorage.setItem(UNIT_KEY, next); } catch { /* the choice lasts for this page only */ }
  };
  const report = developReportOfSettings((name) => shownValue(form, name), platesFile, sites !== null, props.terrain, unit);
  // A site the rules over all sites leave empty, and what to change (not once each site has its own rules)
  const emptySites = development === undefined || perSite ? null : emptySitesNote(development, numberOrNull("allocation"));
  const siteColumns = messages.developSiteResultColumns;
  // Each site is read against its own FAR: the sites' table follows the unit chosen even when the block has no FAR of its own
  const siteUnit = [messages.developUnitSuffix[unit]];
  const [permitsName, permitsUnits] = messages.developPermitsColumn[unit];
  const buildSeconds = development?.build_seconds ?? null;

  const metres = (name: string) => formattedNumber(numberOrNull(name) ?? 0);
  const plotSummary = scope === "own" ? messages.developPlotSummaryPerSite(sites!.length)
    : messages.developPlotSummary(shared.floor_area_ratio === null ? null : formattedNumber(shared.floor_area_ratio),
                                  shared.site_coverage === null ? null : formattedNumber(100 * shared.site_coverage),
                                  shared.height_limit === null ? null : formattedNumber(shared.height_limit), scope === "each");
  const floorsSummary = messages.developFloorsSummary(metres("min_plate_dimension"), metres("ground_floor_height"), metres("floor_height"));
  const rulesMark: StepMark = hasError(PLOT_GROUP) ? "error"
    : scope === "own" || shared.floor_area_ratio !== null || shared.site_coverage !== null ? "done" : "none";
  const massingMark: StepMark = hasError(FLOORS_GROUP, FORM_GROUP) ? "error" : platesFile !== null && !props.outOfDate ? "done" : "none";

  const steps: AccordionStep<DevelopStepName>[] = [
    {
      name: "rules", title: messages.developSteps.rules, notUsableYet: null, mark: rulesMark,
      summary: plotSummary,
      content: (
        <>
          {sites !== null && (
            <SiteRules sites={sites} scope={scope} shared={shared} disabled={disabled} onChange={props.onChange} siteRules={siteRules} lastTableRef={lastTableRef} />
          )}
          {groupView(PLOT_GROUP)}
        </>
      ),
    },
    {
      name: "massing", title: messages.developSteps.massing, notUsableYet: null, mark: massingMark,
      summary: platesFile === null ? messages.developNotBuiltShort : props.outOfDate ? messages.outOfDateForSettings
        : development?.floor_area_target == null ? messages.developMassingSummary(formatNumber(platesFile.total_floor_area_m2), null)
          : messages.developMassingSummary(formatNumber(platesFile.total_floor_area_m2), formatNumber(development.floor_area_target)),
      content: (
        <>
          <details className="develop-floors" open={!floorsFolded || hasError(FLOORS_GROUP)}
                   onToggle={(event) => setFloorsFolded(!event.currentTarget.open)}>
            <summary><span className="develop-floors-title">{messages.developSteps.floors}</span> {floorsSummary}</summary>
            {groupView(FLOORS_GROUP)}
          </details>
          {groupView(FORM_GROUP)}
          {perSite && sites.length > 1 && (
            <SiteTransfer sites={sites} transfer={transfer} siteRules={siteRules} scope={scope} shared={shared} disabled={disabled}
                          onChange={props.onChange} />
          )}
          {platesFile === null ? <p className="develop-note">{messages.developNotBuilt}</p> : (
            <section className={props.outOfDate ? "develop-results envelope-results envelope-results-out-of-date" : "develop-results envelope-results"}>
              {props.outOfDate && <p className="out-of-date-label">{messages.outOfDateForSettings}</p>}
              {emptySites !== null && <p className="develop-empty-sites" role="note">{emptySites}</p>}
              {report !== null && (
                <>
                  {report.units.length > 1 && (
                    <div className="segmented-switch develop-units" role="group" aria-label={messages.developUnitsLabel}>
                      {report.units.map((choice) => (
                        <button key={choice} type="button" aria-pressed={choice === report.unit} onClick={() => chooseUnit(choice)}>
                          {messages.developUnits[choice]}
                        </button>
                      ))}
                    </div>
                  )}
                  {report.meter !== null ? <FarMeterView meter={report.meter} />
                    : report.limit !== null && <div className="develop-meter"><LimitTag limit={report.limit} /></div>}
                  <div className="develop-table-scroll"><table className="develop-results-table" aria-label={messages.developResultsTable}>
                    <thead>
                      <tr>
                        {messages.developTable.headers.map(([name, columnUnits], index) => {
                          const [shownName, shownUnits] = index === 1 ? messages.developTable.floorHeader[report.unit] : [name, columnUnits];
                          return <ColumnHeader key={index} name={shownName} units={shownUnits} />;
                        })}
                      </tr>
                    </thead>
                    <tbody>
                      {report.rows.map((row) => (
                        <tr key={row.kind} className={`develop-row-${row.kind}`}>
                          <th scope="row">
                            {SWATCH_ROWS.includes(row.kind) && <span className="develop-key-swatch" aria-hidden="true" />}
                            {row.label}
                          </th>
                          <td title={row.floorTitle}>{row.floorArea}</td>
                          <td>{row.footprint}{row.footprintShare !== undefined && <span className="develop-share">{row.footprintShare}</span>}</td>
                          <td>{row.storeys}</td><td>{row.height}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table></div>
                  {report.sites !== null && (
                    <>
                      <div className="develop-table-scroll"><table className="develop-sites-table" aria-label={messages.developSitesTable}>
                        <thead>
                          <tr>
                            {/* Each site's FAR (or permitted m²) under its name, so the table fits a narrow panel */}
                            <ColumnHeader name={siteColumns.site} units={[[permitsName, ...permitsUnits].join(" ")]} />
                            <ColumnHeader name={siteColumns.buildable} units={siteUnit} /><ColumnHeader name={siteColumns.extra} units={siteUnit} />
                            {report.sites.transfer && <ColumnHeader name={siteColumns.received} units={siteUnit} />}
                            <ColumnHeader name={siteColumns.cut} units={siteUnit} /><th scope="col">{siteColumns.limit}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.sites.rows.map((row) => (
                            <tr key={row.name} className={row.short ? "develop-site-short" : undefined}>
                              <th scope="row"><span className="develop-site-name">{row.name}</span><span className="develop-site-permits">{row.permits}</span></th>
                              <td>{row.reached}</td><td>{row.extra}</td>
                              {report.sites!.transfer && <td>{row.received}</td>}
                              <td>{row.cut}</td><td>{row.limit}</td>
                            </tr>
                          ))}
                        </tbody>
                        {report.sites.rows.length > 1 && (
                          <tfoot>
                            <tr>
                              <th scope="row"><span className="develop-site-name">{report.sites.total.name}</span>
                                <span className="develop-site-permits">{report.sites.total.permits}</span></th><td>{report.sites.total.reached}</td>
                              <td>{report.sites.total.extra}</td>{report.sites.transfer && <td>{report.sites.total.received}</td>}
                              <td>{report.sites.total.cut}</td><td />
                            </tr>
                          </tfoot>
                        )}
                      </table></div>
                      {report.sites.balance !== null && <BalanceView balance={report.sites.balance} />}
                    </>
                  )}
                  {report.steps !== null && (
                    <details className="develop-fold develop-steps" open>
                      <summary>{messages.developStepsTitle}</summary>
                      <StepsChart steps={report.steps} pickBlocker={props.disabledReason ?? props.pickBlocker}
                                  onPick={(index) => props.onPickStep(SHAPE_STEPS[index])} />
                    </details>
                  )}
                  {report.storeys !== null && (
                    <details className="develop-fold develop-storeys">
                      <summary>{messages.developStoreysTitle}</summary>
                      <StoreyChart storeys={report.storeys.rows} figureHead={messages.developFloorHead[report.unit]} />
                    </details>
                  )}
                  {report.notes.length > 0 && <ul className="develop-notes">{report.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
                </>
              )}
              <button type="button" className="link-button" onClick={props.onGoToOutputs}>{messages.filesInOutputs}</button>
            </section>
          )}
        </>
      ),
    },
  ];
  return (
    <div className="develop-view" aria-label={messages.developTitle}>
      <StepAccordion steps={steps} openStep={openStep} onOpenStep={setOpenStep}
                     pinnedAction={<>
                       {props.disabledReason !== null && <p className="step-reason">{props.disabledReason}</p>}
                       {props.disabledReason === null && platesFile !== null && props.outOfDate && (
                         <p className="develop-rebuild" role="status">{messages.developRebuild}</p>
                       )}
                       {buildSeconds !== null && buildSeconds > SLOW_BUILD_SECONDS && (
                         <p className="develop-slow">{messages.developSlowBuild(secondsText(buildSeconds))}</p>
                       )}
                       {props.buildButton}
                     </>} />
    </div>
  );
}
