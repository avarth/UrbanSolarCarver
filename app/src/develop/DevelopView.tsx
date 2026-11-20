// The Develop workspace (design/develop-workspace.md): a panel over the 3D view with the development settings (FAR, coverage, height
// limit, plot area, allocation, keep side) and the building massing's, Build massing, and the massing built: the figures of its
// plates.json development block, the table of storeys and its downloads. With drawn sites the plot area is their area, said and not
// asked. The view draws the massing (ProjectWorkspace's layers of Develop).
import type { ReactNode } from "react";
import { messages } from "../messages";
import type { FormState } from "../settings_form/form_state";
import { settingsForStep } from "../settings_form/presentation";
import { SettingGroup } from "../settings_form/SettingGroup";
import { StoreyTable, type PlatesFile } from "../steps/EnvelopeAndMassingStep";
import type { ExportDownload } from "../steps/ExportStep";
import { formatNumber } from "../format_numbers";
import { developFigures, type Development } from "./develop_figures";
import "./develop.css";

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
  /** The drawn sites' area while the maximum volume comes from them; null for a mesh maximum volume (the plot area is typed). */
  sitesPlotArea: number | null;
  terrain: boolean;
}

export function DevelopView(props: DevelopViewProps) {
  const { form, platesFile, sitesPlotArea } = props;
  const groups = settingsForStep("develop", form.mode, [], (name) => !(sitesPlotArea !== null && name === "plot_area"));
  const development = platesFile?.development;
  return (
    <div className="develop-view" data-covers-view-left>
      <section className="develop-panel" aria-label={messages.developTitle}>
        <h2 className="develop-panel-title">{messages.developTitle}</h2>
        {props.disabledReason !== null && <p className="step-reason">{props.disabledReason}</p>}
        {groups.map((group) => (
          <SettingGroup key={group.title} group={group} form={form} onChange={props.onChange} disabled={props.disabledReason !== null} />
        ))}
        {sitesPlotArea !== null && <p className="develop-plot-area">{messages.developPlotAreaFromSites(formatNumber(sitesPlotArea, messages.units.squareMetres))}</p>}
        {props.buildButton}
        {platesFile === null ? <p className="develop-plot-area">{messages.developNotBuilt}</p> : (
          <section className={props.outOfDate ? "envelope-results envelope-results-out-of-date" : "envelope-results"}>
            {props.outOfDate && <p className="out-of-date-label">{messages.outOfDateForSettings}</p>}
            {development !== undefined && (
              <ul className="develop-figures">
                {developFigures(development, { reached: platesFile.total_floor_area_m2, typedPlotArea: sitesPlotArea === null, terrain: props.terrain })
                  .map((line) => <li key={line}>{line}</li>)}
              </ul>
            )}
            {platesFile.plates.length > 0 && <StoreyTable platesFile={platesFile} />}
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
      </section>
    </div>
  );
}
