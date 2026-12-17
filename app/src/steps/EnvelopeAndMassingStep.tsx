// The Envelope step (UX 5.6): its settings, Build envelope and the volume of the last envelope, greyed and saying so when built from
// settings or a carving that changed since. The link that opens the run report ends the step. The building massing is built in the
// Develop workspace (DevelopView), which uses the table of storeys below (storeys numbered from 1, a swatch of each storey's colour in
// the 3D view, a bold total).
import type { ReactNode } from "react";
import type { RunSummary } from "../api_client/client";
import { messages } from "../messages";
import type { FormState } from "../settings_form/form_state";
import { settingsForStep } from "../settings_form/presentation";
import { SettingGroup } from "../settings_form/SettingGroup";
import { storeyColour } from "../viewer/colour_scales";
import { NumberTile } from "../common/NumberTile";
import { formatNumber } from "../format_numbers";
import "../theme/panels.css";

type EnvelopeSummary = NonNullable<RunSummary["envelope"]>;

/** The building massing's plates.json, as much of it as the step reads (heights in model coordinates, metres). */
export interface PlatesFile {
  plates: { floor: number; z_bottom: number; z_top: number; area_m2: number }[];
  floor_area_m2_per_floor: number[];
  total_floor_area_m2: number;
}

export interface StoreyRow {
  /** 0 for the ground storey, as the engine counts floors and names the parts of plates.obj. */
  floorIndex: number;
  /** Heights in metres above the bottom of the lowest storey (storey 1, the ground storey, when it has plates). */
  bottom: number;
  top: number;
  area: number;
}

/** One row per storey that has plates, from the ground up, its heights measured from the bottom of the lowest storey. */
export function storeyRows(platesFile: PlatesFile): StoreyRow[] {
  const rows = storeyRowsInModelHeights(platesFile);
  const ground = rows.length > 0 ? rows[0].bottom : 0;
  return rows.map((row) => ({ ...row, bottom: row.bottom - ground, top: row.top - ground }));
}

/** The storeys with the heights plates.json gives, in model coordinates. */
function storeyRowsInModelHeights(platesFile: PlatesFile): StoreyRow[] {
  const rows = new Map<number, StoreyRow>();
  for (const plate of platesFile.plates) {
    const row = rows.get(plate.floor);
    if (row === undefined) {
      rows.set(plate.floor, { floorIndex: plate.floor, bottom: plate.z_bottom, top: plate.z_top,
                              area: platesFile.floor_area_m2_per_floor[plate.floor] ?? plate.area_m2 });
    } else {
      row.bottom = Math.min(row.bottom, plate.z_bottom);
      row.top = Math.max(row.top, plate.z_top);
    }
  }
  return [...rows.values()].sort((first, second) => first.floorIndex - second.floorIndex);
}

/** The number of storeys the 3D view colours (the highest floor with a plate, plus one), so the swatches match its colours. */
export function colouredStoreyCount(platesFile: PlatesFile): number {
  return platesFile.plates.reduce((count, plate) => Math.max(count, plate.floor + 1), 0);
}

const heightText = (metres: number) => formatNumber(metres, undefined, 1);

export function StoreyTable({ platesFile }: { platesFile: PlatesFile }) {
  const storeyCount = colouredStoreyCount(platesFile);
  return (
    <table className="storey-table">
      <caption>{messages.floorAreaPerStorey}</caption>
      <thead>
        <tr>
          <th scope="col">{messages.storeyColumns.storey}</th>
          <th scope="col">{messages.storeyColumns.bottom}</th>
          <th scope="col">{messages.storeyColumns.top}</th>
          <th scope="col">{messages.storeyColumns.area}</th>
        </tr>
      </thead>
      <tbody>
        {storeyRows(platesFile).map((row) => (
          <tr key={row.floorIndex}>
            <th scope="row">
              <span className="storey-swatch" style={{ background: storeyColour(row.floorIndex, storeyCount) }} aria-hidden="true" />
              {messages.storeyRowLabel(row.floorIndex + 1)}
            </th>
            <td>{heightText(row.bottom)}</td>
            <td>{heightText(row.top)}</td>
            <td>{formatNumber(row.area)}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <th scope="row">{messages.totalRow}</th>
          <td />
          <td />
          <td>{formatNumber(platesFile.total_floor_area_m2)}</td>
        </tr>
      </tfoot>
    </table>
  );
}

export interface EnvelopeAndMassingStepProps {
  form: FormState;
  onChange: (values: Record<string, unknown>) => void;
  /** Why the settings cannot be changed now (a run of the project); null when they can. */
  disabledReason: string | null;
  /** The numbers of the envelope built (exporting not missing); null when none is. */
  envelope: EnvelopeSummary | null;
  /** The filled volume of the maximum volume the carving started from, in m³, shown beside the envelope's; null when unknown. */
  maxVolumeM3: number | null;
  /** The envelope was built from settings or a carving that changed since. */
  envelopeOutOfDate: boolean;
  /** Build envelope, with the reason it waits and the progress of its run. */
  envelopeButton: ReactNode;
  /** The progress of a build started from Criteria's pinned bar, which opened this step. */
  buildFeedback: ReactNode;
  /** The run report exists. */
  hasRunReport: boolean;
  onOpenRunReport: () => void;
  /** Goes to the Outputs workspace, where the envelope's files are (Files in Outputs, once it is built). */
  onGoToOutputs: () => void;
}

/** The envelope's results, greyed with the out-of-date label when it was built from what changed since. */
function PartResults({ outOfDate, children }: { outOfDate: boolean; children: ReactNode }) {
  return (
    <section className={outOfDate ? "envelope-results envelope-results-out-of-date" : "envelope-results"}>
      {outOfDate && <p className="out-of-date-label">{messages.outOfDateForSettings}</p>}
      {children}
    </section>
  );
}

export function EnvelopeAndMassingStep(props: EnvelopeAndMassingStepProps) {
  const { form, onChange, disabledReason, envelope } = props;
  return (
    <div className="envelope-step">
      {disabledReason !== null && <p className="step-reason">{disabledReason}</p>}
      {props.buildFeedback}
      <div className="build-part">
        {settingsForStep("envelope_and_massing", form.mode).map((group) => (
          <SettingGroup key={group.title} group={group} form={form} onChange={onChange} disabled={disabledReason !== null} />
        ))}
        {props.envelopeButton}
        {envelope !== null && envelope.envelope_volume_m3 !== null && (
          <PartResults outOfDate={props.envelopeOutOfDate}>
            <div className="number-tiles number-tiles-two">
              <NumberTile label={messages.envelopeVolume} value={formatNumber(envelope.envelope_volume_m3)} unit={messages.units.cubicMetres}
                          help={messages.envelopeVolumeHelp} />
              {props.maxVolumeM3 !== null && (
                <NumberTile label={messages.maximumVolumeMeasured} value={formatNumber(props.maxVolumeM3)} unit={messages.units.cubicMetres}
                            help={messages.maximumVolumeMeasuredHelp} />
              )}
            </div>
          </PartResults>
        )}
      </div>
      {envelope !== null && <button type="button" className="link-button" onClick={props.onGoToOutputs}>{messages.filesInOutputs}</button>}
      {props.hasRunReport && <button type="button" className="link-button" onClick={props.onOpenRunReport}>{messages.openRunReport}</button>}
    </div>
  );
}
