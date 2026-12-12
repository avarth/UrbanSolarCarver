// The layers menu of UX 8.2, top right of the 3D view: the layers of the current mode and results, each with a check box; a
// layer whose stage has no result says so; the sky dome and the base image have a slider on their row. A row can be locked with a note
// (while view features are painted): its check box shows the state and cannot be changed. Kept small (design/layers-panel-compact.md):
// every name on one line, cut with "..." and whole on hover; the sets under Surface sets fold under a button, each marked by how the
// criterion in question uses it (design/geometry-visibility.md, "The Layers menu"); a layer's note sits behind an (i); the list scrolls
// inside the room the right-hand column of the view leaves it over the legend. Pointing at a set's row says so (onPartPointed), for the
// view to draw the set (design/surface-set-hover.md).
import { useId, useRef, useState, type KeyboardEvent } from "react";
import { usePointedRow } from "../hooks/row_pointing";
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
  /** Entries under this one, each with its own check box and mark (the surface sets). */
  parts?: LayersMenuPart[];
  /** What a layer without data says, in place of the stage's note. */
  note?: string;
  /**
   * The band of the view features, or the view targets under Surface sets: whether they show what is still seen (true) or the features
   * or targets (false); absent: no switch.
   */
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
  /**
   * The square before the name: filled or hatched in *colour* (a test surface or a view target of the criterion in question), or a
   * small square of the faint grey (a set it does not use); null: none.
   */
  mark: { kind: "filled" | "hatched" | "faint"; colour: string } | null;
  /** The row's tooltip: the whole name, and how the criterion in question uses the set. */
  title: string;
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
  /** The pointer or the focus entered the row of a part (its id), or left it (null). */
  onPartPointed?: (name: LayerName, partId: string | null) => void;
  onSkyDomeOpacityChange: (opacity: number) => void;
  onBaseImageOpacityChange: (opacity: number) => void;
  /** The switch Features | Still seen on the band's row, or Targets | Still seen on the Surface sets row, was pressed. */
  onStillSeenChange?: (stillSeen: boolean) => void;
}

/** A view target's mark: diagonal lines in *colour* inside a thin square of it, as the view hatches the target. */
const hatchedMarkStyle = (colour: string) => ({
  borderColor: colour,
  backgroundImage: `repeating-linear-gradient(135deg, ${colour} 0 1.5px, transparent 1.5px 3.5px)`,
});

const NO_LAYERS: ReadonlySet<LayerName> = new Set();
const toggled = (layers: ReadonlySet<LayerName>, name: LayerName): ReadonlySet<LayerName> => {
  const next = new Set(layers);
  if (!next.delete(name)) next.add(name);
  return next;
};

export function LayersMenu({ entries, skyDomeOpacity, baseImageOpacity, theme, onVisibleChange, onPartVisibleChange, onPartPointed, onSkyDomeOpacityChange, onBaseImageOpacityChange,
                             onStillSeenChange }: LayersMenuProps) {
  const [open, setOpen] = useState(false);
  const pointPart = usePointedRow<{ layer: LayerName; partId: string }>(({ layer, partId }, pointed) => onPartPointed?.(layer, pointed ? partId : null));
  // The layers whose rows are folded away, and those whose note is shown: neither is remembered once the view goes
  const [folded, setFolded] = useState<ReadonlySet<LayerName>>(NO_LAYERS);
  const [notesShown, setNotesShown] = useState<ReadonlySet<LayerName>>(NO_LAYERS);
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
          {[...entries].sort((first, second) => LAYER_NAMES.indexOf(first.name) - LAYER_NAMES.indexOf(second.name)).map((entry) => {
            const name = messages.layerNames[entry.name];
            const usable = entry.available && entry.locked === undefined;
            const hasParts = entry.parts !== undefined && entry.parts.length > 0;
            const partsShown = hasParts && !folded.has(entry.name);
            const about = usable && entry.note !== undefined ? entry.note : null;
            const slider = !usable ? null : entry.name === "sky_dome"
              ? { label: messages.skyDomeTransparency, value: Math.round((1 - skyDomeOpacity) * 100), change: (value: number) => onSkyDomeOpacityChange(1 - value / 100) }
              : entry.name === "base_image"
                ? { label: messages.baseImageOpacity, value: Math.round(baseImageOpacity * 100), change: (value: number) => onBaseImageOpacityChange(value / 100) }
                : null;
            return (
              <li key={entry.name}>
                <div className="viewer-layer-row">
                  <label>
                    <input type="checkbox" checked={entry.available && entry.visible} disabled={!entry.available || entry.locked !== undefined}
                           ref={(input) => { if (input) input.indeterminate = entry.partlyVisible === true; }}
                           onChange={(event) => onVisibleChange(entry.name, event.target.checked)} />
                    <span className="viewer-layer-name" title={name}>{name}</span>
                  </label>
                  {about !== null && (
                    <button type="button" className="viewer-layer-info" aria-label={messages.layerAbout(name)} title={about} aria-expanded={notesShown.has(entry.name)}
                            onClick={() => setNotesShown(toggled(notesShown, entry.name))}>i</button>
                  )}
                  {hasParts && (
                    <button type="button" className="viewer-layer-fold" aria-label={messages.layerPartsFold(name)} aria-expanded={partsShown}
                            onClick={() => setFolded(toggled(folded, entry.name))}>{partsShown ? "\u25be" : "\u25b8"}</button>
                  )}
                  {slider !== null && (
                    <input type="range" min="0" max="100" step="5" value={slider.value} aria-label={slider.label} title={slider.label}
                           onChange={(event) => slider.change(Number(event.target.value))} />
                  )}
                </div>
                {partsShown && (
                  <ul className="viewer-layer-parts" aria-label={name}>
                    {entry.parts!.map((part) => (
                      <li key={part.id} {...pointPart(`${entry.name}/${part.id}`, { layer: entry.name, partId: part.id })}>
                        <label title={part.title}>
                          <input type="checkbox" checked={part.visible} aria-describedby={`${panelId}-set-${part.id}`} onChange={(event) => onPartVisibleChange?.(entry.name, part.id, event.target.checked)} />
                          {part.mark !== null && (
                            <span className={`viewer-set-mark viewer-set-mark-${part.mark.kind}`} aria-hidden="true"
                                  style={part.mark.kind === "hatched" ? hatchedMarkStyle(part.mark.colour) : { background: part.mark.colour }} />
                          )}
                          <span className="viewer-layer-name">{part.label}</span>
                        </label>
                        <span id={`${panelId}-set-${part.id}`} className="visually-hidden">{part.title}</span>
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
                {about !== null && notesShown.has(entry.name) && <p className="viewer-layer-note viewer-muted">{about}</p>}
                {usable && entry.stillSeen !== undefined && (
                  <div className="segmented-switch viewer-band-shading" role="group" aria-label={messages.viewBandShadingLabel}>
                    {([false, true] as const).map((stillSeen) => (
                      <button key={String(stillSeen)} type="button" aria-pressed={entry.stillSeen === stillSeen} onClick={() => onStillSeenChange?.(stillSeen)}>
                        {(entry.name === "test_surfaces" ? messages.viewTargetShadings : messages.viewBandShadings)[stillSeen ? "still_seen" : "plain"]}
                      </button>
                    ))}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
