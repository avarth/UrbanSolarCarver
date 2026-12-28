// The Backdrop button of the view's toolbar and its small panel: what lies under, over and around the model
// rather than the model itself, behind one button, so the toolbar stays short. A row each for the base image, the sky dome and the distant features: a check box that shows or hides
// it, a Transparency slider for the base image and the sky dome, and for the distant features their note and the Features | Still seen
// switch when a Views run offers it. A row with nothing to show is greyed with its reason; a locked row (while painting) says why. The
// panel closes with Esc (the focus goes back to the button), a click outside it, or the button.
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { messages } from "../messages";
import type { ViewportTheme } from "../viewer/scene";
import "./overlays.css";

export type BackdropName = "base_image" | "sky_dome" | "view_features";

export interface BackdropRow {
  name: BackdropName;
  visible: boolean;
  /** Why there is nothing to show (the row is greyed, its check box cannot be changed); null when there is. */
  unavailable: string | null;
  /** Why the check box cannot be changed now (while painting): it shows *visible*, and no switch or slider shows. */
  locked?: string;
  /** The layer's opacity, 0 to 1, shown as its transparency; absent: no slider. */
  opacity?: number;
  /** The row's note, behind an i. */
  note?: string;
  /** Whether the band shows what is still seen (true) or the features (false); absent: no switch. */
  stillSeen?: boolean;
}

interface BackdropMenuProps {
  rows: readonly BackdropRow[];
  theme: ViewportTheme;
  onVisibleChange: (name: BackdropName, visible: boolean) => void;
  onOpacityChange: (name: BackdropName, opacity: number) => void;
  onStillSeenChange?: (stillSeen: boolean) => void;
}

function BackdropIcon() {
  return (
    <svg viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"
         aria-hidden="true">
      <path d="M3 13a7 7 0 0 1 14 0" />
      <path d="M2 16h16" />
      <path d="M5.5 16l2-2.5 2 1.5 2.5-3 2.5 4" />
    </svg>
  );
}

export function BackdropMenu({ rows, theme, onVisibleChange, onOpacityChange, onStillSeenChange }: BackdropMenuProps) {
  const [open, setOpen] = useState(false);
  const [notesShown, setNotesShown] = useState<ReadonlySet<BackdropName>>(new Set());
  const panelId = useId();
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  // A click outside the button and the panel closes it
  useEffect(() => {
    if (!open) return;
    const closeOutside = (event: MouseEvent) => {
      if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("click", closeOutside);
    return () => document.removeEventListener("click", closeOutside);
  }, [open]);
  const closeOnEscape = (event: KeyboardEvent) => {
    if (event.key !== "Escape" || !open) return;
    setOpen(false);
    button.current?.focus();
  };
  const toggleNote = (name: BackdropName) => {
    const next = new Set(notesShown);
    if (!next.delete(name)) next.add(name);
    setNotesShown(next);
  };
  return (
    <div ref={root} className="viewer-backdrop" onKeyDown={closeOnEscape}>
      <button ref={button} type="button" className="viewer-backdrop-button" aria-label={messages.backdrop} title={messages.backdropHint}
              aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}>
        <BackdropIcon />
      </button>
      {open && (
        <div id={panelId} className="viewer-overlay viewer-layers-menu viewer-backdrop-panel" data-viewport-theme={theme}>
          <ul className="viewer-layers-panel" aria-label={messages.backdrop}>
            {rows.map((row) => {
              const name = messages.layerNames[row.name];
              const usable = row.unavailable === null && row.locked === undefined;
              return (
                <li key={row.name}>
                  <div className="viewer-layer-row">
                    <label>
                      <input type="checkbox" checked={row.unavailable === null && row.visible} disabled={!usable}
                             onChange={(event) => onVisibleChange(row.name, event.target.checked)} />
                      <span className="viewer-layer-name" title={name}>{name}</span>
                    </label>
                    {usable && row.note !== undefined && (
                      <button type="button" className="viewer-layer-info" aria-label={messages.layerAbout(name)} title={row.note}
                              aria-expanded={notesShown.has(row.name)} onClick={() => toggleNote(row.name)}>i</button>
                    )}
                    {usable && row.opacity !== undefined && (
                      <input type="range" min="0" max="100" step="5" value={Math.round((1 - row.opacity) * 100)}
                             aria-label={messages.backdropTransparency(name)} title={messages.backdropTransparency(name)}
                             onChange={(event) => onOpacityChange(row.name, 1 - Number(event.target.value) / 100)} />
                    )}
                  </div>
                  {row.unavailable !== null && <p className="viewer-layer-note viewer-muted">{row.unavailable}</p>}
                  {row.unavailable === null && row.locked !== undefined && <p className="viewer-layer-note viewer-muted">{row.locked}</p>}
                  {usable && row.note !== undefined && notesShown.has(row.name) && <p className="viewer-layer-note viewer-muted">{row.note}</p>}
                  {usable && row.stillSeen !== undefined && (
                    <div className="segmented-switch viewer-band-shading" role="group" aria-label={messages.viewBandShadingLabel}>
                      {([false, true] as const).map((stillSeen) => (
                        <button key={String(stillSeen)} type="button" aria-pressed={row.stillSeen === stillSeen} onClick={() => onStillSeenChange?.(stillSeen)}>
                          {messages.viewBandShadings[stillSeen ? "still_seen" : "plain"]}
                        </button>
                      ))}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
