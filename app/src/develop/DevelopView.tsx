// The Develop workspace (design/develop-workspace.md): the left panel, in steps as Carve's (one open at a time, each with its mark and,
// while closed, its summary), with Build massing pinned under them:
// - Rules: FAR, coverage and height limit as plain numbers (each empty for no limit) and the plot area (the maximum volume's footprint
//   or a typed value); with drawn sites, the rules for all sites as one plot or for each site, and their area; then height or spread
//   in five steps and the keep side;
// - Massing: the floors (heights, grid module, permitted exceedance, stacking), folded once a massing is built; then the massing
//   built: a status line and one table (what the rules permit, what the envelope holds alone and within the rules, the buildable
//   form, the extra within the envelope, the floors received, the floors cut by it), the sites' table with the block's totals and
//   what could be transferred (rules per site), the five steps of height or spread compared and the storeys (folded), the downloads.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { messages } from "../messages";
import { shownValue, type FormState } from "../settings_form/form_state";
import { settingsForStep, type SettingGroupView } from "../settings_form/presentation";
import { SettingGroup } from "../settings_form/SettingGroup";
import type { PlatesFile } from "../steps/EnvelopeAndMassingStep";
import type { ExportDownload } from "../steps/ExportStep";
import { formatNumber, formattedNumber } from "../format_numbers";
import type { StepMark } from "../stages";
import { StepAccordion, type AccordionStep } from "../workspace/StepAccordion";
import { developReport, type Development, type RowKind } from "./develop_figures";
import { SiteRules, type SiteOfDevelop, type SiteRuleValues } from "./SiteRules";
import { nearestShapeStep, SHAPE_STEPS } from "../settings_form/widgets/ShapeSteps";
import "./develop.css";

export type DevelopStepName = "rules" | "massing";

/** The setting groups (setting_presentation.json): the plot's and the form's in Rules, the floors' in Massing. */
const PLOT_GROUP = "Plot";
const FORM_GROUP = "Form";
const FLOORS_GROUP = "Floors";
/** The rows of the results table that carry the swatch of a colour of the view. */
const SWATCH_ROWS: readonly RowKind[] = ["form", "room", "received", "outside"];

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
  /** The massing's downloads (its mesh and its data). */
  downloads: ExportDownload[];
  onDownload: (download: ExportDownload) => void;
  /** The drawn sites while the maximum volume comes from them; null for a mesh maximum volume (the plot area is its own setting). */
  sites: SiteOfDevelop[] | null;
  terrain: boolean;
}

export function DevelopView(props: DevelopViewProps) {
  const { form, platesFile, sites } = props;
  const perSite = sites !== null && shownValue(form, "rules_per_site") === true;
  const transfer = perSite && shownValue(form, "transfer_shortfall") === true;
  // With drawn sites the plot area is theirs; with rules per site each site's FAR, coverage and height limit are in its row
  const sharedRules = new Set(["floor_area_ratio", "site_coverage", "height_limit"]);
  const groups = settingsForStep("develop", form.mode, [], (name) => !(sites !== null && name === "plot_area") && !(perSite && sharedRules.has(name)));
  const numberOrNull = (name: string) => { const value = shownValue(form, name); return typeof value === "number" ? value : null; };
  const shared: SiteRuleValues = { floor_area_ratio: numberOrNull("floor_area_ratio"), site_coverage: numberOrNull("site_coverage"),
                                   height_limit: numberOrNull("height_limit") };
  const development = platesFile?.development;
  const fieldExtras = { plot_area: { footprintArea: development?.max_volume_footprint_m2 ?? null } };
  const disabled = props.disabledReason !== null;
  const groupsNamed = (...titles: string[]): SettingGroupView[] => groups.filter((group) => titles.includes(group.title));
  const groupView = (title: string) => groupsNamed(title).map((group) => (
    <SettingGroup key={group.title} group={group} form={form} onChange={props.onChange} disabled={disabled} fieldExtras={fieldExtras} untitled foldless />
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

  const report = platesFile === null || development === undefined ? null
    : developReport(development, { reached: platesFile.total_floor_area_m2, heightLimit: perSite ? null : shared.height_limit, terrain: props.terrain,
                                   allocation: numberOrNull("allocation") });
  const siteColumns = messages.developSiteResultColumns;
  const leastStep = report?.steps?.find((step) => step.least) ?? null;
  const storeyColumns = messages.developStoreyColumns;

  const metres = (name: string) => formattedNumber(numberOrNull(name) ?? 0);
  const plotSummary = perSite ? messages.developPlotSummaryPerSite(sites.length)
    : messages.developPlotSummary(shared.floor_area_ratio === null ? null : formattedNumber(shared.floor_area_ratio),
                                  shared.site_coverage === null ? null : formattedNumber(100 * shared.site_coverage),
                                  shared.height_limit === null ? null : formattedNumber(shared.height_limit));
  const formSummary = messages.developFormSummary(
    messages.shapeStepShortNames[SHAPE_STEPS.indexOf(nearestShapeStep(numberOrNull("allocation")) as (typeof SHAPE_STEPS)[number])],
    messages.keepSideChoices[String(shownValue(form, "keep_side") ?? "frontage")]);
  const floorsSummary = messages.developFloorsSummary(metres("min_plate_dimension"), metres("ground_floor_height"), metres("floor_height"));
  const rulesMark: StepMark = hasError(PLOT_GROUP, FORM_GROUP) ? "error"
    : perSite || shared.floor_area_ratio !== null || shared.site_coverage !== null ? "done" : "none";
  const massingMark: StepMark = hasError(FLOORS_GROUP) ? "error" : platesFile !== null && !props.outOfDate ? "done" : "none";

  const steps: AccordionStep<DevelopStepName>[] = [
    {
      name: "rules", title: messages.developSteps.rules, notUsableYet: null, mark: rulesMark,
      summary: `${plotSummary}; ${formSummary.charAt(0).toLowerCase()}${formSummary.slice(1)}`,
      content: (
        <>
          {sites !== null && (
            <SiteRules sites={sites} perSite={perSite} transfer={transfer} shared={shared} disabled={disabled} onChange={props.onChange}
                       siteRules={(shownValue(form, "site_rules") as Record<string, Partial<SiteRuleValues>> | null) ?? null} />
          )}
          {groupView(PLOT_GROUP)}
          {groupView(FORM_GROUP)}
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
          <details className="develop-floors" open={platesFile === null || hasError(FLOORS_GROUP)}>
            <summary><span className="develop-floors-title">{messages.developSteps.floors}</span> {floorsSummary}</summary>
            {groupView(FLOORS_GROUP)}
          </details>
          {platesFile === null ? <p className="develop-note">{messages.developNotBuilt}</p> : (
            <section className={props.outOfDate ? "develop-results envelope-results envelope-results-out-of-date" : "develop-results envelope-results"}>
              {props.outOfDate && <p className="out-of-date-label">{messages.outOfDateForSettings}</p>}
              {report !== null && (
                <>
                  {report.status !== null && (
                    <p className={report.status.short ? "develop-status develop-status-short" : "develop-status"}>{report.status.text}</p>
                  )}
                  <div className="develop-table-scroll"><table className="develop-results-table" aria-label={messages.developResultsTable}>
                    <thead>
                      <tr>{messages.developTable.columns.map((column, index) => <th key={index} scope="col">{column}</th>)}</tr>
                    </thead>
                    <tbody>
                      {report.rows.map((row) => (
                        <tr key={row.kind} className={`develop-row-${row.kind}`}>
                          <th scope="row">
                            {SWATCH_ROWS.includes(row.kind) && <span className="develop-key-swatch" aria-hidden="true" />}
                            {row.label}
                          </th>
                          <td>{row.floorArea}{row.floorShare !== undefined && <span className="develop-share">{row.floorShare}</span>}</td>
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
                            <th scope="col">{siteColumns.site}</th><th scope="col">{siteColumns.permits}</th>
                            <th scope="col">{siteColumns.buildable}</th><th scope="col">{siteColumns.extra}</th>
                            {report.sites.transfer && <th scope="col">{siteColumns.received}</th>}
                            <th scope="col">{siteColumns.cut}</th><th scope="col">{siteColumns.limit}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.sites.rows.map((row) => (
                            <tr key={row.name} className={row.short ? "develop-site-short" : undefined}>
                              <th scope="row">{row.name}</th><td>{row.permits}</td><td>{row.reached}</td><td>{row.extra}</td>
                              {report.sites!.transfer && <td>{row.received}</td>}
                              <td>{row.cut}</td><td>{row.limit}</td>
                            </tr>
                          ))}
                        </tbody>
                        {report.sites.rows.length > 1 && (
                          <tfoot>
                            <tr>
                              <th scope="row">{report.sites.total.name}</th><td>{report.sites.total.permits}</td><td>{report.sites.total.reached}</td>
                              <td>{report.sites.total.extra}</td>{report.sites.transfer && <td>{report.sites.total.received}</td>}
                              <td>{report.sites.total.cut}</td><td />
                            </tr>
                          </tfoot>
                        )}
                      </table></div>
                      {report.sites.balance !== null && <p className="develop-balance">{report.sites.balance}</p>}
                    </>
                  )}
                  {report.steps !== null && (
                    <details className="develop-fold develop-steps">
                      <summary>
                        {messages.developStepsTitle}
                        <span className="develop-fold-note">
                          {leastStep !== null ? messages.developStepsLeast(leastStep.name) : messages.developStepsSame}
                        </span>
                      </summary>
                      <div className="develop-table-scroll"><table className="develop-steps-table" aria-label={messages.developStepsTable}>
                        <thead>
                          <tr>{messages.developStepsColumns.map((column, index) => <th key={index} scope="col">{column}</th>)}</tr>
                        </thead>
                        <tbody>
                          {report.steps.map((step) => (
                            <tr key={step.name} className={[step.current ? "develop-step-current" : "", step.least ? "develop-step-least" : ""].join(" ").trim() || undefined}>
                              <th scope="row">{step.name}{step.current && <span className="develop-share">{messages.developStepBuilt}</span>}</th>
                              <td>{step.buildable}</td><td>{step.short}</td><td>{step.cut}</td><td>{step.storeys}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table></div>
                    </details>
                  )}
                  {report.storeys !== null && (
                    <details className="develop-fold develop-storeys">
                      <summary>{messages.developStoreysTitle}</summary>
                      <div className="develop-table-scroll"><table className="develop-storeys-table" aria-label={messages.developStoreysTitle}>
                        <thead>
                          <tr>
                            <th scope="col">{storeyColumns.storey}</th><th scope="col">{storeyColumns.bottom}</th><th scope="col">{storeyColumns.floor}</th>
                            {report.storeys.extra && <th scope="col">{storeyColumns.extra}</th>}
                            {report.storeys.received && <th scope="col">{storeyColumns.received}</th>}
                            {report.storeys.cut && <th scope="col">{storeyColumns.cut}</th>}
                          </tr>
                        </thead>
                        <tbody>
                          {report.storeys.rows.map((row) => (
                            <tr key={row.label}>
                              <th scope="row">{row.label}</th><td>{row.bottom}</td><td>{row.floor}</td>
                              {report.storeys!.extra && <td>{row.extra}</td>}
                              {report.storeys!.received && <td>{row.received}</td>}
                              {report.storeys!.cut && <td>{row.cut}</td>}
                            </tr>
                          ))}
                        </tbody>
                      </table></div>
                    </details>
                  )}
                  {report.notes.length > 0 && <ul className="develop-notes">{report.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
                </>
              )}
              <ul className="download-list">
                {props.downloads.map((download) => (
                  <li key={download.label}>
                    <button type="button" className="link-button" disabled={download.waitsForRun} onClick={() => props.onDownload(download)}>{download.label}</button>
                    {download.outOfDate && <span className="out-of-date-tag">{messages.outOfDateFile}</span>}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      ),
    },
  ];
  return (
    <div className="develop-view" aria-label={messages.developTitle}>
      <StepAccordion steps={steps} openStep={openStep} onOpenStep={setOpenStep}
                     pinnedAction={<>{props.disabledReason !== null && <p className="step-reason">{props.disabledReason}</p>}{props.buildButton}</>} />
    </div>
  );
}
