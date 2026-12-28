// Develop's figures drawn rather than said (develop_figures.ts gives the numbers), in the colours of the view: blue the buildable
// form, orange the floors received, green the extra, red the cut, hatched what not even the maximum volume holds.
// - FarMeterView: the floor area built against the floor area FAR permits (the mark), with the shortfall and the limit that binds;
// - BalanceView: with rules per site, what the short sites miss, the extra of the others and what could move (or what moved), in m2
//   (what a transfer trades) with each one's share of the floor area FAR permits the block;
// - StepsChart: the five steps from vertical to spread development with the same rules, each drawn as its block, with its floor
//   area, storeys and footprint under it, the step built shaded;
// - StoreyChart: each storey as a bar, from the top down, as a section.
// Each bar part names itself and its floor area in its tooltip.
import type { CSSProperties } from "react";
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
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

/** The buildable floor area against what FAR permits, in words and as a bar; the mark on the bar, where the permitted floor area
 *  lies, is named under it (on the side with room for the word). The parts up to FAR come first (the form, the floors received, the
 *  cut and what not even the maximum volume holds add up to it when the form is short), then the extra the envelope still holds,
 *  so the mark always divides what reaches FAR from the room left. */
export function FarMeterView({ meter }: { meter: FarMeter }) {
  const parts: [BarPart, number][] = [["form", meter.buildable], ["received", meter.received], ["outside", meter.cut],
                                      ["beyond", meter.beyond], ["room", meter.extra]];
  const scale = Math.max(meter.permitted, parts.reduce((sum, [, value]) => sum + value, 0));
  const at = scale > 0 ? (100 * meter.permitted) / scale : 0;
  return (
    <div className={meter.short > 0 ? "develop-meter develop-meter-short" : "develop-meter"} aria-label={messages.developMeter}>
      <div className="develop-meter-figures">
        <span className="develop-meter-label">{messages.developMeterLabel}</span>
        <span className="develop-meter-built">{meter.figures.built}</span>
        <span className="develop-meter-of">{meter.figures.of}</span>
        <span className="develop-meter-status">
          {meter.figures.status !== null && (
            <span className={meter.short > 0 ? "develop-meter-under" : "develop-meter-met"} title={meter.short > 0 ? undefined : messages.developFarMetHelp}>{meter.figures.status}</span>)}
        </span>
      </div>
      <Bar parts={parts} scale={scale} mark={meter.permitted} />
      <div className="develop-meter-scale">
        <span className="develop-meter-mark-label" style={at > 50 ? { right: `${100 - at}%` } : { left: `${at}%` }}>{messages.developMeterMark}</span>
      </div>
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

/** The five steps drawn as blocks: each one's height against its footprint, both on the scale of the largest of the five, with a
 *  line between storeys; under them a row of floor area. Each block's tooltip adds its storeys and its coverage (or footprint).
 *  Each block is a button: a click builds that step (*onPick* with its allocation), unless *pickBlocker* says why it waits. */
export function StepsChart({ steps, onPick, pickBlocker }: { steps: StepRow[]; onPick: (allocation: number) => void; pickBlocker: string | null }) {
  const tallest = Math.max(...steps.map((step) => step.heightM), 1e-9);
  const widest = Math.max(...steps.map((step) => step.footprintM2), 1e-9);
  const cellClass = (step: StepRow, ...more: string[]) =>
    [step.current ? "develop-step-current" : "", ...more].filter((name) => name !== "").join(" ") || undefined;
  const any = steps.some((step) => step.current);
  const rows: [string, string, (step: StepRow) => string][] = [["floor", messages.developStepRows.floor, (step) => step.buildable]];
  const footprintName = steps[0].coverage ? messages.developStepRows.coverage : messages.developStepRows.footprint;
  return (
    <table className="develop-steps-chart" aria-label={messages.developStepsTable}>
      <thead>
        {any && (
          <tr className="develop-step-tags">
            <td className="develop-step-labels" />
            {steps.map((step) => <td key={step.name} className={cellClass(step)}>{step.current && messages.developStepCurrent}</td>)}
          </tr>
        )}
        <tr>
          <td className={any ? undefined : "develop-step-labels"} />
          {steps.map((step) => {
            const title = [messages.shapeStepNames[step.index], partTitle("form", step.floorM2),
                           `${messages.developStepRows.storeys}: ${step.storeys}`, `${footprintName}: ${step.footprint}`,
                           ...(step.shortM2 !== null && step.shortM2 > 0 ? [`${messages.developBalanceRows.short}: ${step.short}`] : [])].join("\n");
            return (
              <th key={step.name} scope="col" className={cellClass(step, "develop-step")}>
                <button type="button" className="develop-step-pick" aria-label={step.name} aria-pressed={step.current}
                        title={step.current ? title : `${title}\n${pickBlocker ?? messages.developStepPick}`}
                        disabled={!step.current && pickBlocker !== null} onClick={() => { if (!step.current) onPick(step.allocation); }}>
                  <span className="develop-step-frame">
                    <span className="develop-step-block"
                          style={{ width: percent(step.footprintM2, widest), height: percent(step.heightM, tallest),
                                   "--storeys": Math.max(1, step.storeyCount) } as CSSProperties} />
                  </span>
                </button>
              </th>
            );
          })}
        </tr>
        <tr className="develop-step-axis">
          <td />
          <td colSpan={steps.length}><span>{messages.developStepAxis[0]}</span><span>{messages.developStepAxis[1]}</span></td>
        </tr>
      </thead>
      <tbody>
        {rows.map(([key, label, figure]) => (
          <tr key={key} className={`develop-step-${key}`}>
            <th scope="row">{label}</th>
            {steps.map((step) => (
              <td key={step.name} className={cellClass(step, key === "floor" && step.least ? "develop-step-least" : "")}>{figure(step)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function StoreyChart({ storeys, figureHead }: { storeys: StoreyRow[]; figureHead: string }) {
  const parts = (row: StoreyRow): [BarPart, number][] =>
    [["form", row.floorM2], ["received", row.receivedM2], ["room", row.extraM2], ["outside", row.cutM2]];
  const scale = Math.max(...storeys.map((row) => parts(row).reduce((sum, [, value]) => sum + value, 0)), 1);
  return (
    <>
    <div className="develop-storey-head" aria-hidden="true"><span>{messages.developStoreyHead}</span><span>{figureHead}</span></div>
    <ol className="develop-storey-chart" aria-label={messages.developStoreysTitle}>
      {[...storeys].reverse().map((row) => (
        <li key={row.label} className="develop-chart-row" title={`${row.label}, ${row.bottom} m`}>
          <span className="develop-chart-label">{row.number}</span>
          <Bar parts={parts(row)} scale={scale} />
          <span className="develop-chart-figure">{row.floor}</span>
        </li>
      ))}
    </ol>
    </>
  );
}
