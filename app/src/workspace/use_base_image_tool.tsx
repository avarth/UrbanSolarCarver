// The alignment tool of the base image open in the view (design/base-image.md, 4.2): which one, starting it (the open tool's button
// closes it again), Apply, and the aligner the view shows. One tool of the view at a time: starting an alignment tool ends the site, block and ground tools and
// picking on the surroundings, and any of those ends it, as do leaving Inputs' Base image section and a run. Apply saves the alignment as
// one step of Undo and closes the tool; a refused save keeps it open with the reason. A finished tool (its result shown on the image) is
// kept, as by Apply, when another tool starts, its own button closes it or the section is left, so the tools refine one another; only
// Cancel and Esc drop it. What a model click snaps to is gathered once per
// change of the maximum volume, the context, the sites and the blocks, and only while a tool is open.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type * as THREE from "three";
import type { Alignment } from "../base_image/alignment";
import type { AlignToolKind } from "../base_image/align_tool";
import { BaseImageAligner } from "../base_image/BaseImageAligner";
import { snapCandidates } from "../base_image/snap_candidates";
import type { Site } from "../sites/site_geometry";
import type { Point3 } from "../viewer/local_origin";
import type { ViewerScene } from "../viewer/scene";
import type { BaseImageState } from "./use_base_image";

interface BaseImageToolOptions {
  baseImage: BaseImageState;
  /** Whether the tools of the view work now: Inputs shows the Base image section and no run is in progress. */
  open: boolean;
  /** A site, block or ground tool, or picking on the surroundings, is on: it ends the alignment tool. */
  otherToolOn: boolean;
  /** Ends those other tools; called when an alignment tool starts. */
  endOtherTools: () => void;
  origin: Point3;
  northDeg: number;
  /** What a model click snaps to: the maximum volume and the context (local coordinates), the sites' and blocks' outlines. */
  snapTo: { maxVolume: THREE.BufferGeometry | null; context: THREE.BufferGeometry | null; sites: Site[]; blocks: Site[] };
}

export interface BaseImageTool {
  /** The tool open; null: none. */
  kind: AlignToolKind | null;
  /** Starts the tool, or closes it when it is the one open. */
  start: (kind: AlignToolKind) => void;
  /** The tool of the view while one is open; null: none. */
  aligner: ((scene: ViewerScene) => ReactNode) | null;
}

export function useBaseImageTool({ baseImage, open, otherToolOn, endOtherTools, origin, northDeg, snapTo }: BaseImageToolOptions): BaseImageTool {
  const [kind, setKind] = useState<AlignToolKind | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  // Counts the tools started and closed, so the answer to an Apply comes to nothing once its tool is closed or another one started
  const toolRun = useRef(0);
  const { alignment, size, preview, showPreview } = baseImage;
  // A finished result when the tools stopped working (the section left, a run started): kept, as by Apply, by the effect below
  const [keptOnLeaving, setKeptOnLeaving] = useState<Alignment | null>(null);

  if (kind !== null && (!open || otherToolOn || alignment === null || size === null)) {
    if (!open && !applying && preview !== null && alignment !== null) setKeptOnLeaving(preview);
    setKind(null);
    setRefusal(null);
    setApplying(false);
    showPreview(null);
  }

  useEffect(() => {
    if (keptOnLeaving !== null) void baseImage.apply(keptOnLeaving);
  }, [keptOnLeaving]);   // eslint-disable-line react-hooks/exhaustive-deps -- once per result kept; baseImage is a new object every render

  const close = () => {
    toolRun.current += 1;
    setKind(null);
    setRefusal(null);
    setApplying(false);
    showPreview(null);
  };
  const start = (next: AlignToolKind) => {
    // The open tool's finished result, shown on the image; one already being applied is saved by that Apply
    const finished = kind !== null && !applying ? preview : null;
    if (next === kind) {
      if (finished !== null) apply(finished);
      else close();
      return;
    }
    toolRun.current += 1;
    endOtherTools();
    setKind(next);
    setRefusal(null);
    setApplying(false);
    if (finished !== null) {
      // Stored at once, so the next tool works from it; a refusal puts the image back and shows in the next tool's bar
      const run = toolRun.current;
      void baseImage.apply(finished).then((refused) => {
        if (refused !== null && toolRun.current === run) setRefusal(refused);
      });
    }
    showPreview(null);
  };
  const apply = (next: Alignment) => {
    const run = toolRun.current;
    setApplying(true);
    void baseImage.apply(next).then((refused) => {
      if (toolRun.current === run) setApplying(false);
      if (toolRun.current !== run) return;
      if (refused === null) close();
      else setRefusal(refused);
    });
  };

  const toolOpen = kind !== null;
  const { maxVolume, context, sites, blocks } = snapTo;
  const [originX, originY, originZ] = origin;
  const candidates = useMemo(
    () => (toolOpen ? snapCandidates([maxVolume, context], [originX, originY, originZ], [...sites, ...blocks].map((site) => site.points)) : null),
    [toolOpen, maxVolume, context, sites, blocks, originX, originY, originZ],
  );

  const aligner = kind === null || alignment === null || size === null || candidates === null ? null : (scene: ViewerScene) => (
    <BaseImageAligner scene={scene} origin={origin} kind={kind} alignment={alignment} size={size} northDeg={northDeg} candidates={candidates}
                      onPreview={showPreview} onApply={apply} onClose={close} refusal={refusal} applying={applying} />
  );
  return { kind, start, aligner };
}
