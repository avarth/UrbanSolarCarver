// The layers menu of UX 8.2, top right of the 3D view: the layers of the current mode and results, each with a check box; a
// layer whose stage has no result says so; the sky dome entry has a transparency slider. A row can be locked with a note (while view
// features are painted): its check box shows the state and cannot be changed.
import { useId, useRef, useState, type KeyboardEvent } from "react";
import { messages } from "../messages";
import { LAYER_NAMES } from "../viewer/layers";
import type { LayerName, ViewportTheme } from "../viewer/scene";
import "./overlays.css";

export interface LayersMenuEntry {
  name: LayerName;
  available: boolean;       // false: the layer belongs to this mode, but the last run stopped before its stage
  visible: boolean;
  /** Some but not all of the parts are shown: the check box is half checked. */
  partlyVisible?: boolean;
  /** Entries under this one, each with its own check box and swatch (the test surfaces of each criterion). */
  parts?: LayersMenuPart[];
  /** What a layer without data says, in place of the stage's note. */
  note?: string;
  /** The band of the view features: whether it shows what is still seen (true) or the features (false); absent: no switch. */
  stillSeen?: boolean;
  /**
   * Why the row cannot be changed now (while view features are painted): its check box shows *visible* and cannot be changed, this
   * text takes the place of the note, and no switch or slider shows.
   */
  locked?: string;
}

export interface LayersMenuPart {
  id: string;
  label: string;
  colour: string | null;     // "#RRGGBB" of the swatch
  visible: boolean;
}

interface LayersMenuProps {
  entries: LayersMenuEntry[];
  skyDomeOpacity: number;
  /** The base image's opacity, 0 to 1. */
  baseImageOpacity: number;
  theme: ViewportTheme;
  onVisibleChange: (name: LayerName, visible: boolean) => void;
  onPartVisibleChange?: (name: LayerName, partId: string, visible: boolean) => void;
  onSkyDomeOpacityChange: (opacity: number) => void;
  onBaseImageOpacityChange: (opacity: number) => void;
  /** The switch Features | Still seen on the band's row was pressed. */
  onStillSeenChange?: (stillSeen: boolean) => void;
}

export function LayersMenu({ entries, skyDomeOpacity, baseImageOpacity, theme, onVisibleChange, onPartVisibleChange, onSkyDomeOpacityChange, onBaseImageOpacityChange, onStillSeenChange }: LayersMenuProps) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const closeOnEscape = (event: KeyboardEvent) => {
    if (event.key !== "Escape") return;
    setOpen(false);
    button.current?.focus();
  };
  return (
    <div className="viewer-overlay viewer-layers-menu" data-viewport-theme={theme} onKeyDown={closeOnEscape}>
      <button ref={button} type="button" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}>{messages.layers}</button>
      {open && (
        <ul id={panelId} className="viewer-layers-panel">
          {[...entries].sort((first, second) => LAYER_NAMES.indexOf(first.name) - LAYER_NAMES.indexOf(second.name)).map((entry) => (
            <li key={entry.name}>
              <label>
                <input type="checkbox" checked={entry.available && entry.visible} disabled={!entry.available || entry.locked !== undefined}
                       ref={(input) => { if (input) input.indeterminate = entry.partlyVisible === true; }}
                       onChange={(event) => onVisibleChange(entry.name, event.target.checked)} />
                {messages.layerNames[entry.name]}
              </label>
              {entry.parts && entry.parts.length > 0 && (
                <ul className="viewer-layer-parts" aria-label={messages.layerNames[entry.name]}>
                  {entry.parts.map((part) => (
                    <li key={part.id}>
                      <label>
                        <input type="checkbox" checked={part.visible} onChange={(event) => onPartVisibleChange?.(entry.name, part.id, event.target.checked)} />
                        {part.colour !== null && <span className="viewer-criterion-swatch" style={{ background: part.colour }} aria-hidden="true" />}
                        {part.label}
                      </label>
                    </li>
                  ))}
                </ul>
              )}
              {!entry.available && (
                <p className="viewer-layer-note viewer-muted">
                  {entry.note ?? (entry.name === "carved_by_criterion" ? messages.carvedByCriterionMissing : messages.noResultForStage)}
                </p>
              )}
              {entry.available && entry.locked !== undefined && <p className="viewer-layer-note viewer-muted">{entry.locked}</p>}
              {entry.available && entry.locked === undefined && entry.note !== undefined && <p className="viewer-layer-note viewer-muted">{entry.note}</p>}
              {entry.available && entry.locked === undefined && entry.stillSeen !== undefined && (
                <div className="segmented-switch viewer-band-shading" role="group" aria-label={messages.viewBandShadingLabel}>
                  {([false, true] as const).map((stillSeen) => (
                    <button key={String(stillSeen)} type="button" aria-pressed={entry.stillSeen === stillSeen} onClick={() => onStillSeenChange?.(stillSeen)}>
                      {messages.viewBandShadings[stillSeen ? "still_seen" : "features"]}
                    </button>
                  ))}
                </div>
              )}
              {entry.available && entry.locked === undefined && entry.name === "sky_dome" && (
                <label className="viewer-sky-dome-slider">
                  {messages.skyDomeTransparency}
                  <input type="range" min="0" max="100" step="5" value={Math.round((1 - skyDomeOpacity) * 100)}
                         onChange={(event) => onSkyDomeOpacityChange(1 - Number(event.target.value) / 100)} />
                </label>
              )}
              {entry.available && entry.locked === undefined && entry.name === "base_image" && (
                <label className="viewer-sky-dome-slider">
                  {messages.baseImageOpacity}
                  <input type="range" min="0" max="100" step="5" value={Math.round(baseImageOpacity * 100)}
                         onChange={(event) => onBaseImageOpacityChange(Number(event.target.value) / 100)} />
                </label>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
