// Which layers of the 3D pane are shown.
//
// Four things decide, the first that applies: the painting of the distant
// features, the user's tick, the sky dome hidden earlier on this computer, and
// the layers of the open step.
import { useState } from "react";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import type { LayerName } from "../viewer/scene";
import type { ViewBandDrawing } from "./viewer_pane_types";

const SKY_DOME_HIDDEN_KEY = "usc.skyDomeHidden";

// The sky dome and the sun path stand on the same circle as the band.
const PAINTING_SHOWS: Partial<Record<LayerName, boolean>> = { view_features: true, sky_dome: false, sun_path: false };

/** Return whether painting alone decides if the layer is shown. */
export const isDecidedByPainting = (name: LayerName): boolean => PAINTING_SHOWS[name] !== undefined;

/** Return whether the user hid the sky dome. False if storage is blocked. */
function rememberedSkyDomeHidden(): boolean {
  try {
    return window.localStorage.getItem(SKY_DOME_HIDDEN_KEY) === "true";
  } catch {
    return false;
  }
}

function rememberSkyDomeHidden(hidden: boolean): void {
  try {
    if (hidden) window.localStorage.setItem(SKY_DOME_HIDDEN_KEY, "true");
    else window.localStorage.removeItem(SKY_DOME_HIDDEN_KEY);
  } catch {
    // Storage is blocked, so the choice lasts until the pane closes.
  }
}

interface LayerDefaults {
  /** Layers of the open step. A change drops the user's ticks. */
  shownByDefault: readonly LayerName[];
  viewBand: ViewBandDrawing | null;
  isPainting: boolean;
  /** Whether hiding the sky dome is read from and written to this computer. */
  skyDomeChoiceRemembered: boolean;
}

interface LayerChoice {
  isVisible: (name: LayerName) => boolean;
  /** Keep the user's tick for a layer until the step changes. */
  choose: (name: LayerName, visible: boolean) => void;
}

export function useLayerChoice({ shownByDefault, viewBand, isPainting, skyDomeChoiceRemembered }: LayerDefaults): LayerChoice {
  const [ticked, setTicked] = useState<Partial<Record<LayerName, boolean>>>({});
  const [skyDomeHidden, setSkyDomeHidden] = useState(rememberedSkyDomeHidden);
  useChangedDuringRender(shownByDefault.join(","), () => setTicked({}));

  const shownByStep = (name: LayerName): boolean => {
    if (name === "inspect_surfaces") return true;
    if (name === "sky_dome" && skyDomeChoiceRemembered && skyDomeHidden) return false;
    if (name === "view_features") return viewBand !== null && viewBand.startsHidden !== true;
    // The base volume shows with the maximum volume, whose dotted edges mark
    // the maximum height. Without them the base volume looks like the whole
    // site.
    if (name === "base_volume") return shownByDefault.includes("max_volume") || shownByDefault.includes("base_volume");
    return shownByDefault.includes(name);
  };
  const isVisible = (name: LayerName) => (isPainting ? PAINTING_SHOWS[name] : undefined) ?? ticked[name] ?? shownByStep(name);

  const choose = (name: LayerName, visible: boolean) => {
    setTicked((choices) => ({ ...choices, [name]: visible }));
    if (name === "sky_dome" && skyDomeChoiceRemembered) {
      rememberSkyDomeHidden(!visible);
      setSkyDomeHidden(!visible);
    }
  };
  return { isVisible, choose };
}
