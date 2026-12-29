// The base image of the open project: the user's own map or plan, which the service keeps with its alignment
// and opacity, decoded here into the plane the view draws in its base_image slot. The plane is built once per stored file (its
// version); a new alignment, local origin or opacity moves or fades the same plane. The alignment's changes have their own Undo and
// Redo (up to 50 steps, as the sites'); a removed image can be added back, with the alignment and opacity it had, until the next
// add or removal. A change the service refuses puts back what was shown before and resolves with the reason.
// An image without a stored alignment (just added, or a file replaced by hand at another size) gets the starting placement once,
// saved at once and not as a step of Undo; Reset saves the starting placement of that moment. So the alignment shown is always one
// the service stores: a later change of north or of the maximum volume leaves the image where it is. The turn is
// shown against north, so for a north-up map aligned to the model it says how far the north setting is off.
// While a two-point match in the view has its four clicks, the plane shows the alignment it fits (the preview) instead of the stored
// one; the preview is not saved and is not a step of Undo.
import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import type * as THREE from "three";
import {
  addBaseImage, baseImageFileUrl, failureTextOf, getBaseImage, removeBaseImage, reportServiceProblem, restoreBaseImage, saveBaseImageAlignment,
  saveBaseImageOpacity, type BaseImageInfo,
} from "../api_client/client";
import { messages } from "../messages";
import { useProjectSession } from "../api_client/project_session";
import { startingAlignment, type Alignment, type ImageSize, type PlanPoint } from "../base_image/alignment";
import { inputProblemText } from "../common/InputBox";
import { baseImageLayer, placeBaseImage, planeSizeFromBitmap, setBaseImageOpacity } from "../viewer/base_image_layer";
import { disposeLayer } from "../viewer/layers";
import { loadImageBitmap } from "../viewer/loaders";
import type { Bounds3, Point3 } from "../viewer/local_origin";

const UNDO_DEPTH = 50;
const OPACITY_SAVE_DELAY_MILLISECONDS = 300;
const STARTING_OPACITY = 0.7;       // the service's, for an image added without one

export interface BaseImageState {
  /** The service's record; null without an image. */
  info: BaseImageInfo | null;
  /** From the decoded bitmap (which follows the file's EXIF orientation); null until it is decoded. */
  size: ImageSize | null;
  /** Set when the browser cannot decode the stored file (a kind it does not read, a truncated file, one too large for memory); null otherwise. */
  decodeProblem: string | null;
  /** The stored alignment; null without an image, or until a new image is decoded and given its starting placement. */
  alignment: Alignment | null;
  /** The alignment the plane shows instead of the stored one, not saved; null: the plane shows the stored alignment. */
  preview: Alignment | null;
  showPreview: (alignment: Alignment | null) => void;
  /** The plane for the base_image slot of the view; null without an image or until it is decoded. */
  layer: THREE.Mesh | null;
  /** The decoded image the plane shows, from which another view makes a plane of its own; null with the plane. Closed when another image replaces it. */
  bitmap: ImageBitmap | null;
  opacity: number;
  /** Adds the image, or replaces the one there; resolves with the reason it was refused, or null. */
  add: (file: File) => Promise<string | null>;
  remove: () => Promise<string | null>;
  /** The last removal and its undo, until the next add or removal. */
  removal: { name: string; undo: () => Promise<string | null> } | null;
  /** Stores a new alignment, one step of Undo. */
  apply: (next: Alignment) => Promise<string | null>;
  /** Stores the starting placement as it is now, one step of Undo. */
  reset: () => Promise<string | null>;
  /** Shown at once, saved once the slider has rested 300 ms. */
  setOpacity: (opacity: number) => void;
  undo: () => void;
  redo: () => void;
  canUndo: boolean;
  canRedo: boolean;
}

interface BaseImageOptions {
  project: string;
  /** The plan of the joined maximum volume's bounds (model coordinates), which the starting placement is centred on; null: none. */
  planBounds: [PlanPoint, PlanPoint] | null;
  /** The north shown, for the starting placement's top (read only when the starting placement is made). */
  northDeg: number;
  /** The local origin the view draws around. */
  origin: Point3;
}

/** The plan of a box in model coordinates: its lowest and highest x and y; null for none. */
export function planBoundsOf(bounds: Bounds3 | null): [PlanPoint, PlanPoint] | null {
  return bounds === null ? null : [[bounds[0][0], bounds[0][1]], [bounds[1][0], bounds[1][1]]];
}

/** The stored file decoded, and the plane made from it. */
interface Decoded {
  version: string;
  bitmap: ImageBitmap;
  mesh: THREE.Mesh;
  size: ImageSize;
}

/** A removed image as its undo adds it back. */
interface Removal {
  name: string;
  keptAs: string;
  alignment: Alignment | null;
  opacity: number;
}

/** What a save of the alignment came to: stored, or not (with the reason to show; null when the app shows the service's problem). */
type AlignmentSave = { saved: true } | { saved: false; refusal: string | null };

export function useBaseImage({ project, planBounds, northDeg, origin }: BaseImageOptions): BaseImageState {
  const { token, onServiceProblem } = useProjectSession();
  const [info, setInfo] = useState<BaseImageInfo | null>(null);
  // The alignment as stored (null: no image, or not placed yet); shown at once when changed, put back when a save is refused
  const [stored, setStored] = useState<Alignment | null>(null);
  const [preview, setPreview] = useState<Alignment | null>(null);
  const [opacity, setOpacityState] = useState(STARTING_OPACITY);
  const [decoded, setDecoded] = useState<Decoded | null>(null);
  // The stored file (by version) the browser could not decode; another file, or none, is no longer a problem
  const [undecodableVersion, setUndecodableVersion] = useState<string | null>(null);
  const [undoStack, setUndoStack] = useState<Alignment[]>([]);
  const [redoStack, setRedoStack] = useState<Alignment[]>([]);
  const [removal, setRemoval] = useState<Removal | null>(null);
  // The opacity waiting for the slider to rest, and its timer
  // The version whose starting placement was saved, or is being saved: it is saved once
  const placedVersion = useRef<string | null>(null);
  const pendingOpacity = useRef<{ opacity: number; timer: ReturnType<typeof setTimeout> } | null>(null);

  useEffect(() => {
    let stale = false;
    getBaseImage(token, project).then((reply) => {
      if (stale) return;
      setInfo(reply.image);
      setStored(reply.image?.alignment ?? null);
      setOpacityState(reply.image?.opacity ?? STARTING_OPACITY);
    }).catch((error) => {
      if (!stale) reportServiceProblem(error, onServiceProblem);
    });
    return () => {
      stale = true;
    };
  }, [token, project, onServiceProblem]);

  // A decoded image without a stored alignment: the starting placement, made from the bounds and north of this moment, shown and
  // saved (not a step of Undo). A save that fails leaves it shown; the next change stores a whole alignment again.
  const placeAtStartIfUnplaced = useEffectEvent((placed: string, imageSize: ImageSize) => {
    if (stored !== null || placedVersion.current === placed) return;
    placedVersion.current = placed;
    const start = startingAlignment(imageSize, planBounds, northDeg);
    setStored(start);
    saveBaseImageAlignment(token, project, start).then((reply) => {
      setInfo(reply.image);
      setStored(reply.image?.alignment ?? start);
    }).catch((error) => reportServiceProblem(error, onServiceProblem));
  });

  // The plane is made again only for another stored file
  const version = info?.version ?? null;
  useEffect(() => {
    if (version === null) return;
    let stale = false;
    loadImageBitmap(baseImageFileUrl(project, version), token).then((bitmap) => {
      if (stale) {
        bitmap.close();
        return;
      }
      const decodedSize = planeSizeFromBitmap(bitmap);
      setDecoded({ version, bitmap, mesh: baseImageLayer(bitmap), size: decodedSize });
      placeAtStartIfUnplaced(version, decodedSize);
    }).catch((error) => {
      if (stale) return;
      // A file the browser cannot decode (a DOMException) leaves the view without the plane; the box says so
      if (error instanceof DOMException) setUndecodableVersion(version);
      else reportServiceProblem(error, onServiceProblem);
    });
    return () => {
      stale = true;
    };
  }, [token, project, version, onServiceProblem]);
  // The texture and the bitmap are freed when another plane replaces this one, and when the project closes
  useEffect(() => {
    if (decoded === null) return;
    return () => {
      disposeLayer(decoded.mesh);
      decoded.bitmap.close();
    };
  }, [decoded]);

  const shown = decoded !== null && decoded.version === version ? decoded : null;
  const size = shown?.size ?? null;
  const layer = shown?.mesh ?? null;
  const bitmap = shown?.bitmap ?? null;
  const alignment = stored;
  const decodeProblem = version !== null && undecodableVersion === version ? messages.baseImageCannotDecode : null;
  const placed = preview ?? alignment;
  // Placed before the view draws its next frame (the view draws again when the alignment, origin or opacity changes)
  const [originX, originY, originZ] = origin;
  useLayoutEffect(() => {
    if (layer !== null && placed !== null && size !== null) placeBaseImage(layer, placed, size, [originX, originY, originZ]);
  }, [layer, placed, size, originX, originY, originZ]);
  useLayoutEffect(() => {
    if (layer !== null) setBaseImageOpacity(layer, opacity);
  }, [layer, opacity]);

  // An opacity still waiting to be saved is saved when the project closes
  useEffect(() => {
    const waiting = pendingOpacity;
    return () => {
      if (waiting.current === null) return;
      clearTimeout(waiting.current.timer);
      saveBaseImageOpacity(token, project, waiting.current.opacity).catch(() => {});      // the page is leaving the project
      waiting.current = null;
    };
  }, [token, project]);
  const cancelPendingOpacity = () => {
    if (pendingOpacity.current !== null) clearTimeout(pendingOpacity.current.timer);
    pendingOpacity.current = null;
  };
  const setOpacity = (next: number) => {
    setOpacityState(next);
    cancelPendingOpacity();
    const timer = setTimeout(() => {
      pendingOpacity.current = null;
      saveBaseImageOpacity(token, project, next).catch((error) => reportServiceProblem(error, onServiceProblem));
    }, OPACITY_SAVE_DELAY_MILLISECONDS);
    pendingOpacity.current = { opacity: next, timer };
  };

  /** A new image (added, replaced or added back): its record and alignment, and no Undo of an alignment that was another image's. */
  const takeNewImage = (image: BaseImageInfo | null, keptOpacity: number | null) => {
    setInfo(image);
    setStored(image?.alignment ?? null);
    setPreview(null);
    if (keptOpacity === null) setOpacityState(image?.opacity ?? STARTING_OPACITY);
    setUndoStack([]);
    setRedoStack([]);
  };

  const storeAlignment = async (next: Alignment, previous: Alignment): Promise<AlignmentSave> => {
    setStored(next);
    try {
      const reply = await saveBaseImageAlignment(token, project, next);
      setInfo(reply.image);
      setStored(reply.image?.alignment ?? next);
      return { saved: true };
    } catch (error) {
      setStored(previous);
      if (reportServiceProblem(error, onServiceProblem)) return { saved: false, refusal: null };
      return { saved: false, refusal: failureTextOf(error) };
    }
  };
  // Undo and Redo hold whole alignments: there is one to go back to once the image is placed
  const saveUndoable = async (next: Alignment): Promise<string | null> => {
    const previous = stored;
    if (previous === null) return null;
    const outcome = await storeAlignment(next, previous);
    if (!outcome.saved) return outcome.refusal;
    setUndoStack((stack) => [...stack.slice(-(UNDO_DEPTH - 1)), previous]);
    setRedoStack([]);
    return null;
  };
  const undo = () => {
    if (!undoStack.length || stored === null) return;
    const previous = undoStack[undoStack.length - 1];
    setUndoStack((stack) => stack.slice(0, -1));
    setRedoStack((stack) => [...stack, stored]);
    void storeAlignment(previous, stored);
  };
  const redo = () => {
    if (!redoStack.length || stored === null) return;
    const next = redoStack[redoStack.length - 1];
    setRedoStack((stack) => stack.slice(0, -1));
    setUndoStack((stack) => [...stack, stored]);
    void storeAlignment(next, stored);
  };

  const add = async (file: File): Promise<string | null> => {
    setRemoval(null);
    try {
      const reply = await addBaseImage(token, project, file);
      takeNewImage(reply.image, info === null ? null : opacity);       // a replaced image keeps its opacity
      return null;
    } catch (error) {
      if (reportServiceProblem(error, onServiceProblem)) return null;
      return inputProblemText(error, file.name);
    }
  };
  const remove = async (): Promise<string | null> => {
    if (info === null) return null;
    const removed = { name: info.file_name, alignment: stored, opacity };
    try {
      const reply = await removeBaseImage(token, project);
      cancelPendingOpacity();                 // the removal keeps the opacity shown, which its undo gives back
      takeNewImage(reply.image, null);
      setDecoded(null);
      setRemoval(reply.kept_as ? { ...removed, keptAs: reply.kept_as } : null);
      return null;
    } catch (error) {
      if (reportServiceProblem(error, onServiceProblem)) return null;
      return inputProblemText(error, removed.name);
    }
  };
  const undoRemoval = async (undone: Removal): Promise<string | null> => {
    try {
      const reply = await restoreBaseImage(token, project, {
        kept_as: undone.keptAs, file_name: undone.name, alignment: undone.alignment, opacity: undone.opacity,
      });
      takeNewImage(reply.image, null);
      setRemoval(null);
      return null;
    } catch (error) {
      if (reportServiceProblem(error, onServiceProblem)) return null;
      return inputProblemText(error, undone.name);
    }
  };

  return {
    info, size, decodeProblem, alignment, preview, showPreview: setPreview, layer, bitmap, opacity, add, remove,
    removal: removal === null ? null : { name: removal.name, undo: () => undoRemoval(removal) },
    apply: (next) => saveUndoable(next),
    reset: () => (size === null ? Promise.resolve(null) : saveUndoable(startingAlignment(size, planBounds, northDeg))),
    setOpacity,
    undo, redo, canUndo: undoStack.length > 0, canRedo: redoStack.length > 0,
  };
}
