// The rows of the two menus of the 3D pane, Backdrop and Layers.
//
// The base image, the sky dome and the band of distant features are in
// Backdrop. Every other layer is in Layers.
import type { SkippedSurfaces } from "../api_client/client";
import { messages } from "../messages";
import { colourToken } from "../viewer/colour_scales";
import type { LayerName, ViewportTheme } from "../viewer/scene";
import type { BackdropName, BackdropRow } from "./BackdropMenu";
import type { LayersMenuEntry, LayersMenuPart } from "./LayersMenu";
import { isDecidedByPainting } from "./use_layer_choice";
import type { ViewLayers } from "./use_view_layers";
import type { SetUse, SurfaceSetsDrawing } from "./viewer_pane_types";

/** Layers of the Backdrop menu, in its order. */
const BACKDROP_LAYERS: readonly BackdropName[] = ["base_image", "sky_dome", "view_features"];

const isInBackdrop = (name: LayerName): boolean => (BACKDROP_LAYERS as readonly LayerName[]).includes(name);

/** What both menus need to know of the layers. */
export interface MenuLayers {
  /** Layers that have something to show, in the order of the menu. */
  present: readonly LayerName[];
  isVisible: (name: LayerName) => boolean;
  /** Layers without data, because the last run stopped before their stage. */
  missing: readonly LayerName[];
  /** Text for a missing layer, when the reason is another one. */
  missingNotes: Partial<Record<LayerName, string>> | undefined;
  isPainting: boolean;
}

/** Return why a row cannot be changed while the user paints, or undefined. */
export function lockedNote(name: LayerName, isPainting: boolean): string | undefined {
  if (!isPainting || !isDecidedByPainting(name)) return undefined;
  return name === "view_features" ? messages.viewFeaturesLayerNote : messages.hiddenWhilePainting;
}

interface Backdrop {
  band: Pick<ViewLayers["band"], "available" | "stillSeenOffered" | "stillSeen">;
  /** Whether ticking the row asks for a band that is not drawn yet. */
  bandOnRequest: boolean;
  /** Why no band is drawn although features are painted. */
  bandNote: string | null;
  baseImageOpacity: number;
  skyDomeOpacity: number;
}

/** Return the rows of the Backdrop menu. */
export function backdropRows({ present, isVisible, missing, missingNotes, isPainting }: MenuLayers,
                             { band, bandOnRequest, bandNote, baseImageOpacity, skyDomeOpacity }: Backdrop): BackdropRow[] {
  const whyUnavailable = (name: BackdropName): string => {
    if (name === "base_image") return messages.backdropNoBaseImage;
    if (name === "view_features") return bandNote ?? messages.backdropNoDistantFeatures;
    return missing.includes("sky_dome") ? missingNotes?.sky_dome ?? messages.noResultForStage : messages.backdropNoSkyDome;
  };
  return BACKDROP_LAYERS.map((name) => {
    const row: BackdropRow = {
      name,
      visible: isVisible(name),
      unavailable: present.includes(name) ? null : whyUnavailable(name),
      locked: lockedNote(name, isPainting),
    };
    if (name === "base_image") return { ...row, opacity: baseImageOpacity };
    if (name === "sky_dome") return { ...row, opacity: skyDomeOpacity };
    return {
      ...row,
      // A tick made while another band was drawn does not count: ticking the
      // row is what asks for the band.
      visible: row.visible && band.available,
      unavailable: bandOnRequest ? null : row.unavailable,
      note: messages.viewFeaturesLayerNote,
      stillSeen: band.stillSeenOffered ? band.stillSeen : undefined,
    };
  });
}

function markOf(use: SetUse, colour: string | undefined, theme: ViewportTheme): LayersMenuPart["mark"] {
  if (use === "plain" || colour === undefined) return null;
  if (use === "unused") return { kind: "faint", colour: colourToken(theme === "dark" ? "test-surface-unused-on-dark" : "test-surface-unused") };
  return { kind: use === "test_surface" ? "filled" : "hatched", colour };
}

interface SurfaceSetsRow {
  surfaceSets: SurfaceSetsDrawing;
  theme: ViewportTheme;
  /** Whether a part of the test surfaces is drawn grey below a height. */
  isCut: boolean;
  targets: Pick<ViewLayers["targets"], "stillSeenOffered" | "stillSeen">;
}

/** Return the row "Surface sets" with one part for each set. */
function surfaceSetsEntry(isVisible: boolean, { surfaceSets: { rows, criterion }, theme, isCut, targets }: SurfaceSetsRow): LayersMenuEntry {
  const parts = rows.map(({ file, name, use, shown }): LayersMenuPart => ({
    id: file, label: name, mark: markOf(use, criterion?.colour, theme), title: messages.surfaceSetUse(name, use, criterion?.name ?? null), visible: isVisible && shown,
  }));
  const shownParts = parts.filter((part) => part.visible).length;
  return {
    name: "test_surfaces", available: true, visible: shownParts > 0, partlyVisible: shownParts > 0 && shownParts < parts.length, parts,
    note: isCut ? messages.testSurfacesNotCounted : undefined, stillSeen: targets.stillSeenOffered ? targets.stillSeen : undefined,
  };
}

/** Return the text for the skipped surfaces: how many, and for what reasons. */
export function skippedSurfacesLine({ surface_count, surfaces }: SkippedSurfaces): string {
  const counts = new Map<string, number>();
  for (const { reason } of surfaces) counts.set(reason, (counts.get(reason) ?? 0) + 1);
  const why = [...counts].map(([reason, count]) => `${count} ${messages.skippedSurfaceReasons[reason] ?? reason}`).join(", ");
  return messages.skippedSurfacesLine(surfaces.length, surface_count, why);
}

/** Return the rows of the Layers menu: the present layers, then the missing. */
export function layersMenuEntries({ present, isVisible, missing, missingNotes, isPainting }: MenuLayers, surfaceSets: SurfaceSetsRow,
                                  skippedSurfaces: SkippedSurfaces | null): LayersMenuEntry[] {
  const presentEntries = present.filter((name) => !isInBackdrop(name)).map((name): LayersMenuEntry => {
    if (name === "test_surfaces") return surfaceSetsEntry(isVisible(name), surfaceSets);
    return {
      name, available: true, visible: isVisible(name), locked: lockedNote(name, isPainting),
      note: name === "skipped_surfaces" && skippedSurfaces !== null ? skippedSurfacesLine(skippedSurfaces) : undefined,
    };
  });
  const missingEntries = missing.filter((name) => !present.includes(name) && !isInBackdrop(name))
    .map((name): LayersMenuEntry => ({ name, available: false, visible: false, note: missingNotes?.[name] }));
  return [...presentEntries, ...missingEntries];
}
