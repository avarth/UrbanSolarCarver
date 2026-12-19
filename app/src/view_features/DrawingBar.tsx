// The drawing bar of the distant features: it floats over the main view, in its middle, while Inputs shows the Distant features section. It
// names the feature being drawn and holds the tools (Look around, Paint, Erase, Box, and Numbers, whose fields take a row of their own),
// the check boxes "Fade context" and "Include below the horizon", undo and redo, and the status line. The editor keeps its state
// (use_view_features_editor.ts); use_painting.ts works the tools from the scene.
import { messages } from "../messages";
import { ByNumbers, type ByNumbersProps } from "./ByNumbers";
import type { Tool } from "./painting";
import "./view_features.css";

const text = messages.paintTools;
/** What the bar's switch chooses: a painting tool, or the fields of Numbers (the view then turns as with Look around). */
export type BarTool = Tool | "numbers";
const TOOLS: readonly { tool: BarTool; label: string; help: string }[] = [
  { tool: "look", label: text.look, help: text.lookHelp },
  { tool: "paint", label: text.paint, help: text.paintHelp },
  { tool: "erase", label: text.erase, help: text.eraseHelp },
  { tool: "box", label: text.box, help: text.boxHelp },
  { tool: "numbers", label: text.numbers, help: text.numbersHelp },
];

export interface DrawingBarProps {
  /** The active feature; null while there is none. */
  feature: { name: string; colour: string } | null;
  tool: BarTool;
  onTool: (tool: BarTool) => void;
  /** The tools that paint on the band are off (no active feature, no band, or the features have not loaded). */
  paintingOff: boolean;
  /** The status line (why the tools wait, what a stroke left to other features); null: none. */
  note: string | null;
  /** Why nothing can be saved now (a run is in progress): the tools that change squares give it as their title. */
  disabledReason: string | null;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  belowHorizon: boolean;
  onBelowHorizon: (on: boolean) => void;
  fade: boolean;
  onFade: (on: boolean) => void;
  byNumbers: Pick<ByNumbersProps, "onFill" | "onClear" | "disabled">;
  /** The pointer or the focus came into the bar or left it: the keys of undo and redo are the features' then. */
  onHeld: (by: "pointer" | "focus", held: boolean) => void;
}

export function DrawingBar({ feature, tool, onTool, paintingOff, note, disabledReason, canUndo, canRedo, onUndo, onRedo, belowHorizon, onBelowHorizon, fade, onFade,
  byNumbers, onHeld }: DrawingBarProps) {
  const waits = (each: BarTool) => paintingOff && each !== "look" && each !== "numbers";
  return (
    <div className="drawing-bar" role="toolbar" aria-label={text.label} onPointerEnter={() => onHeld("pointer", true)} onPointerLeave={() => onHeld("pointer", false)}
         onFocus={() => onHeld("focus", true)} onBlur={() => onHeld("focus", false)}>
      <div className="drawing-bar-tools">
        {feature !== null && (
          <strong className="drawing-bar-feature">
            <span className="feature-swatch" style={{ background: feature.colour }} aria-hidden="true" />
            <span className="drawing-bar-name">{feature.name}</span>
          </strong>
        )}
        <div className="segmented-switch" role="group" aria-label={text.tools}>
          {TOOLS.map((entry) => (
            <button key={entry.tool} type="button" aria-pressed={tool === entry.tool} disabled={waits(entry.tool)}
                    title={entry.tool === "look" ? entry.help : disabledReason ?? entry.help} onClick={() => onTool(entry.tool)}>{entry.label}</button>
          ))}
        </div>
        <span className="drawing-bar-history">
          <button type="button" className="secondary-button" disabled={!canUndo} title={text.undoHelp} onClick={onUndo}>{text.undo}</button>
          <button type="button" className="secondary-button" disabled={!canRedo} title={text.redoHelp} onClick={onRedo}>{text.redo}</button>
        </span>
        <label className="drawing-bar-toggle" title={text.fadeHelp}>
          <input type="checkbox" aria-label={text.fade} checked={fade} onChange={(event) => onFade(event.target.checked)} />
          <span>{text.fade}</span>
        </label>
        <label className="drawing-bar-toggle" title={disabledReason ?? text.belowHorizonHelp}>
          <input type="checkbox" aria-label={text.belowHorizon} checked={belowHorizon} disabled={disabledReason !== null} onChange={(event) => onBelowHorizon(event.target.checked)} />
          <span>{text.belowHorizon}</span>
        </label>
      </div>
      {tool === "numbers" && <ByNumbers {...byNumbers} featureName={feature?.name ?? null} disabledReason={disabledReason} />}
      {note !== null && <p className="drawing-bar-note" role="status">{note}</p>}
    </div>
  );
}
