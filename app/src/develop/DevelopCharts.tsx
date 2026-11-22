// Develop's figures drawn rather than said (develop_figures.ts gives the numbers), in the colours of the view: blue the buildable
// form, orange the floors received, green the extra, red the cut, hatched what not even the maximum volume holds.
// - FarMeterView: the floor area built against the floor area FAR permits (the mark), with the shortfall and the limit that binds;
// - BalanceView: with rules per site, what the short sites miss, the extra of the others and what could move (or what moved), in m2
//   (what a transfer trades) with each one's share of the floor area FAR permits the block;
// - StepsChart: the five steps of height or spread with the same rules, a column each over its silhouette, the step built outlined;
// - StoreyChart: each storey as a bar, from the top down, as a section.
// Each bar part names itself and its floor area in its tooltip.
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { ShapeSilhouette } from "../settings_form/widgets/ShapeSteps";
import type { FarMeter, SiteBalance, StepRow, StoreyRow } from "./develop_figures";

export type BarPart = "form" | "received" | "room" | "outside" | "beyond" | "transfer";

const percent = (value: number, scale: number) => `${scale > 0 ? (100 * value) / scale : 0}%`;
const partTitle = (part: BarPart, value: number) => `${messages.developParts[part]}: ${formatNumber(value, messages.units.squareMetres)}`;

/** A horizontal bar of *parts* on *scale*; *mark*: where the floor area FAR permits lies. */
export function Bar({ parts, scale, mark }: { parts: [BarPart, number][]; scale: number; mark?: number }) {
  return (
    <div className="develop-bar">
      {parts.filter(([, value]) => value > 0).map(([part, value]) => (
        <span key={part} className={`develop-bar-part develop-bar-${part}`} style={{ width: percent(value, scale) }} title={partTitle(part, value)} />
      ))}
      {mark !== undefined && (
        <span className="develop-bar-mark" style={{ left: percent(mark, scale) }}
              title={`${messages.developTable.rules}: ${formatNumber(mark, messages.units.squareMetres)}`} />
      )}
    </div>
  );
}

/** The limit that binds, as a tag. */
export function LimitTag({ limit }: { limit: string }) {
  return <span className="develop-limit-tag"><span className="develop-limit-tag-name">{messages.developLimit}</span> {limit}</span>;
}

export function FarMeterView({ meter, limit }: { meter: FarMeter; limit: string | null }) {
  const parts: [BarPart, number][] = [["form", meter.buildable], ["received", meter.received], ["room", meter.extra],
                                      ["outside", meter.cut], ["beyond", meter.beyond]];
  const scale = Math.max(meter.permitted, parts.reduce((sum, [, value]) => sum + value, 0));
  return (
    <div className={meter.short > 0 ? "develop-meter develop-meter-short" : "develop-meter"} aria-label={messages.developMeter}>
      <div className="develop-meter-figures">
        <span className="develop-meter-built">{meter.figures.built}</span>
        <span className="develop-meter-of">{meter.figures.of}</span>
        {meter.figures.shortBy !== null && <span className="develop-meter-short-by">{meter.figures.shortBy}</span>}
        {limit !== null && <LimitTag limit={limit} />}
      </div>
      <Bar parts={parts} scale={scale} mark={meter.permitted} />
    </div>
  );
}

export function BalanceView({ balance }: { balance: SiteBalance }) {
  const received = balance.received;
  const rows: [string, number, [BarPart, number][]][] = [
    [messages.developBalanceRows.short, balance.short,
     received === null ? [["outside", balance.short]] : [["received", received], ["outside", balance.short - received]]],
    [messages.developBalanceRows.extra, balance.extra,
     received === null ? [["room", balance.extra]] : [["received", received], ["room", balance.extra - received]]],
    received === null ? [messages.developBalanceRows.transferable, balance.transferable, [["transfer", balance.transferable]]]
      : [messages.developBalanceRows.received, received, [["received", received]]],
  ];
  const scale = Math.max(balance.short, balance.extra);
  return (
    <div className="develop-balance" aria-label={messages.developBalanceTitle}>
      {rows.map(([label, value, parts]) => (
        <div key={label} className="develop-chart-row">
          <span className="develop-chart-label">{label}</span>
          <Bar parts={parts} scale={scale} />
          <span className="develop-chart-figure">
            {formatNumber(value)}
            {balance.permitted !== null && balance.permitted > 0 && <span className="develop-chart-share">{formatNumber(100 * value / balance.permitted)} %</span>}
          </span>
        </div>
      ))}
    </div>
  );
}

export function StepsChart({ steps }: { steps: StepRow[] }) {
  const scale = Math.max(...steps.map((step) => step.floorM2 + (step.shortM2 ?? 0)), 1);
  return (
    <ol className="develop-steps-chart" aria-label={messages.developStepsTable}>
      {steps.map((step) => {
        const title = [messages.shapeStepNames[step.index], partTitle("form", step.floorM2),
                       ...(step.shortM2 !== null && step.shortM2 > 0 ? [`${messages.developBalanceRows.short}: ${step.short} m²`] : [])].join("\n");
        return (
          <li key={step.name} title={title} aria-label={title.replace(/\n/g, ", ")}
              className={["develop-step", step.current ? "develop-step-current" : "", step.least ? "develop-step-least" : ""].join(" ").trim()}>
            <span className="develop-step-column">
              <span className="develop-step-form" style={{ height: percent(step.floorM2, scale) }} />
              {step.shortM2 !== null && step.shortM2 > 0 && <span className="develop-step-short" style={{ height: percent(step.shortM2, scale) }} />}
            </span>
            <ShapeSilhouette index={step.index} />
            <span className="develop-step-figure">{step.buildable}</span>
          </li>
        );
      })}
    </ol>
  );
}

export function StoreyChart({ storeys }: { storeys: StoreyRow[] }) {
  const parts = (row: StoreyRow): [BarPart, number][] =>
    [["form", row.floorM2], ["received", row.receivedM2], ["room", row.extraM2], ["outside", row.cutM2]];
  const scale = Math.max(...storeys.map((row) => parts(row).reduce((sum, [, value]) => sum + value, 0)), 1);
  return (
    <ol className="develop-storey-chart" aria-label={messages.developStoreysTitle}>
      {[...storeys].reverse().map((row) => (
        <li key={row.label} className="develop-chart-row" title={`${row.label}, ${row.bottom} m`}>
          <span className="develop-chart-label">{row.number}</span>
          <Bar parts={parts(row)} scale={scale} />
          <span className="develop-chart-figure">{row.floor}</span>
        </li>
      ))}
    </ol>
  );
}
