// The alignment tool of the base image open in the view (design/base-image.md, 4.2): which one, starting it (the open tool's button
// closes it again), Apply, and the aligner the view shows. One tool of the view at a time: starting an alignment tool ends the site, block and ground tools and
// picking on the surroundings, and any of those ends it, as do closing the Base image panel and a run. Apply saves the alignment as one
// step of Undo and closes the tool; a refused save keeps it open with the reason. What a model click snaps to is gathered once per
// change of the maximum volume, the context, the sites and the blocks, and only while a tool is open.
import { useMemo, useRef, useState, type ReactNode } from "react";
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
  /** Whether the tools of the view work now: the Base image panel open (in any workspace), no run in progress. */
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
  const { alignment, size, showPreview } = baseImage;

  if (kind !== null && (!open || otherToolOn || alignment === null || size === null)) {
    setKind(null);
    setRefusal(null);
    setApplying(false);
    showPreview(null);
  }

  const close = () => {
    toolRun.current += 1;
    setKind(null);
    setRefusal(null);
    setApplying(false);
    showPreview(null);
  };
  const start = (next: AlignToolKind) => {
    if (next === kind) {
      close();
      return;
    }
    toolRun.current += 1;
    endOtherTools();
    setKind(next);
    setRefusal(null);
    setApplying(false);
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
