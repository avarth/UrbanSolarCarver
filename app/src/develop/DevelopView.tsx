// The Develop workspace (design/develop-workspace.md): the left panel, in steps as Carve's (one open at a time, each with its mark and,
// while closed, its summary), with Build massing pinned under them:
// - Plot: FAR, coverage and height limit as plain numbers (each empty for no limit) and the plot area (the maximum volume's footprint
//   or a typed value); with drawn sites, the rules for all sites as one plot or for each site, and their area;
// - Form: height or spread in five steps, and the keep side;
// - Floors: the floor heights, the grid module, the permitted volume exceedance and the stacking;
// - Massing: the massing built: three tiles (what FAR permits, what the envelope holds, what this form reaches), the verdict, the key
//   of the view with its numbers, the sites' table (rules per site), short notes, the table of storeys (folded) and the downloads.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { messages } from "../messages";
import { shownValue, type FormState } from "../settings_form/form_state";
import { settingsForStep, type SettingGroupView } from "../settings_form/presentation";
import { SettingGroup } from "../settings_form/SettingGroup";
import { StoreyTable, type PlatesFile } from "../steps/EnvelopeAndMassingStep";
import type { ExportDownload } from "../steps/ExportStep";
import { NumberTile } from "../common/NumberTile";
import { formatNumber, formattedNumber } from "../format_numbers";
import type { StepMark } from "../stages";
import { StepAccordion, type AccordionStep } from "../workspace/StepAccordion";
import { developReport, type Development } from "./develop_figures";
import { SiteRules, type SiteOfDevelop, type SiteRuleValues } from "./SiteRules";
import { nearestShapeStep, SHAPE_STEPS } from "../settings_form/widgets/ShapeSteps";
import "./develop.css";

export type DevelopStepName = "plot" | "form" | "floors" | "massing";

/** The setting group of each settings step (setting_presentation.json). */
const GROUP_OF_STEP: Record<Exclude<DevelopStepName, "massing">, string> = { plot: "Plot", form: "Form", floors: "Floors" };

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
  // With drawn sites the plot area is theirs; with rules per site each site's FAR, coverage and height limit are in its row
  const sharedRules = new Set(["floor_area_ratio", "site_coverage", "height_limit"]);
  const groups = settingsForStep("develop", form.mode, [], (name) => !(sites !== null && name === "plot_area") && !(perSite && sharedRules.has(name)));
  const numberOrNull = (name: string) => { const value = shownValue(form, name); return typeof value === "number" ? value : null; };
  const shared: SiteRuleValues = { floor_area_ratio: numberOrNull("floor_area_ratio"), site_coverage: numberOrNull("site_coverage"),
                                   height_limit: numberOrNull("height_limit") };
  const development = platesFile?.development;
  const fieldExtras = { plot_area: { footprintArea: development?.max_volume_footprint_m2 ?? null } };
  const disabled = props.disabledReason !== null;
  const groupOf = (step: keyof typeof GROUP_OF_STEP): SettingGroupView[] => groups.filter((group) => group.title === GROUP_OF_STEP[step]);
  const groupView = (step: keyof typeof GROUP_OF_STEP) => groupOf(step).map((group) => (
    <SettingGroup key={group.title} group={group} form={form} onChange={props.onChange} disabled={disabled} fieldExtras={fieldExtras} untitled foldless />
  ));
  const markOf = (step: keyof typeof GROUP_OF_STEP, done: boolean): StepMark => {
    const names = groupOf(step).flatMap((group) => [...group.essential, ...group.folded]).map((view) => view.name);
    return names.some((name) => form.fieldErrors[name] !== undefined) ? "error" : done ? "done" : "none";
  };

  // The massing step opens when a massing is built or loaded; another step stays open while settings are changed
  const [openStep, setOpenStep] = useState<DevelopStepName | null>(platesFile === null ? "plot" : "massing");
  const shownPlates = useRef(platesFile);
  useEffect(() => {
    if (platesFile !== null && platesFile !== shownPlates.current) setOpenStep("massing");
    shownPlates.current = platesFile;
  }, [platesFile]);

  const typedPlotArea = sites === null && typeof shownValue(form, "plot_area") === "number";
  const report = platesFile === null || development === undefined ? null
    : developReport(development, { reached: platesFile.total_floor_area_m2, typedPlotArea, terrain: props.terrain });

  const metres = (name: string) => formattedNumber(numberOrNull(name) ?? 0);
  const steps: AccordionStep<DevelopStepName>[] = [
    {
      name: "plot", title: messages.developSteps.plot, notUsableYet: null,
      summary: perSite ? messages.developPlotSummaryPerSite(sites.length)
        : messages.developPlotSummary(shared.floor_area_ratio === null ? null : formattedNumber(shared.floor_area_ratio),
                                      shared.site_coverage === null ? null : formattedNumber(100 * shared.site_coverage),
                                      shared.height_limit === null ? null : formattedNumber(shared.height_limit)),
      mark: markOf("plot", perSite || shared.floor_area_ratio !== null || shared.site_coverage !== null),
      content: (
        <>
          {sites !== null && (
            <SiteRules sites={sites} perSite={perSite} shared={shared} disabled={disabled} onChange={props.onChange}
                       siteRules={(shownValue(form, "site_rules") as Record<string, Partial<SiteRuleValues>> | null) ?? null} />
          )}
          {groupView("plot")}
        </>
      ),
    },
    {
      name: "form", title: messages.developSteps.form, notUsableYet: null, mark: markOf("form", true),
      summary: messages.developFormSummary(messages.shapeStepShortNames[SHAPE_STEPS.indexOf(nearestShapeStep(numberOrNull("allocation")) as (typeof SHAPE_STEPS)[number])],
                                           messages.keepSideChoices[String(shownValue(form, "keep_side") ?? "frontage")]),
      content: <>{groupView("form")}</>,
    },
    {
      name: "floors", title: messages.developSteps.floors, notUsableYet: null, mark: markOf("floors", true),
      summary: messages.developFloorsSummary(metres("min_plate_dimension"), metres("ground_floor_height"), metres("floor_height")),
      content: <>{groupView("floors")}</>,
    },
    {
      name: "massing", title: messages.developSteps.massing, notUsableYet: null,
      mark: platesFile !== null && !props.outOfDate ? "done" : "none",
      summary: platesFile === null ? messages.developNotBuiltShort : props.outOfDate ? messages.outOfDateForSettings
        : development?.floor_area_target == null ? messages.developMassingSummary(formatNumber(platesFile.total_floor_area_m2), null)
          : messages.developMassingSummary(formatNumber(platesFile.total_floor_area_m2), formatNumber(development.floor_area_target)),
      content: platesFile === null ? <p className="develop-note">{messages.developNotBuilt}</p> : (
        <section className={props.outOfDate ? "develop-results envelope-results envelope-results-out-of-date" : "develop-results envelope-results"}>
          {props.outOfDate && <p className="out-of-date-label">{messages.outOfDateForSettings}</p>}
          {report !== null && (
            <>
              <div className={`number-tiles number-tiles-${report.tiles.length === 3 ? "three" : "two"}`}>
                {report.tiles.map((tile) => <NumberTile key={tile.label} label={tile.label} value={tile.value} unit={tile.unit} />)}
              </div>
              {report.verdict !== null && (
                <p className={report.verdict.short ? "develop-verdict develop-verdict-short" : "develop-verdict"}>{report.verdict.text}</p>
              )}
              <ul className="develop-key" aria-label={messages.developKeyLabel}>
                {report.key.map((line) => (
                  <li key={line.kind} className={`develop-key-${line.kind}`}>
                    <span className="develop-key-swatch" aria-hidden="true" />{line.text}
                  </li>
                ))}
              </ul>
              {report.sites !== null && (
                <table className="develop-sites-table" aria-label={messages.developSitesTable}>
                  <thead>
                    <tr>{messages.developSiteResultColumns.map((column) => <th key={column} scope="col">{column}</th>)}</tr>
                  </thead>
                  <tbody>
                    {report.sites.map((row) => (
                      <tr key={row.name} className={row.short ? "develop-site-short" : undefined}>
                        <th scope="row">{row.name}</th><td>{row.permits}</td><td>{row.reached}</td><td>{row.cut}</td><td>{row.limit}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <ul className="develop-notes">{report.notes.map((note) => <li key={note}>{note}</li>)}</ul>
            </>
          )}
          {platesFile.plates.length > 0 && (
            <details className="develop-storeys">
              <summary>{messages.floorAreaPerStorey}</summary>
              <StoreyTable platesFile={platesFile} />
            </details>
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
