// Test surfaces picked on the surroundings or the maximum volume (design/test-surfaces-on-context.md), and the renaming of a surface set. Picking starts in
// the Site section's Test surfaces box (Pick from surroundings, or Edit picks of a picked set) and ends when the step is not shown any
// more. Use makes a surface set (or adds to one, or saves an edit), which no criterion uses until it is switched on there; the stored
// files, the test surfaces drawn and the stage status are read again. The picker itself is ContextPicker, drawn over the 3D view.
import { useMemo, useState, type ReactNode } from "react";
import type { BufferGeometry } from "three";
import { failureTextOf, getSurfacePicks, pickSurfaceSet, renameSurfaceSet, reportServiceProblem, type InputFileInfo } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import type { Point3 } from "../viewer/local_origin";
import type { ViewerScene } from "../viewer/scene";
import { ContextPicker, type PickTarget, type SurfacePick } from "../viewer_overlays/ContextPicker";

/** Picking test surfaces on the surroundings, from the Site section. */
interface PickingState {
  /** Edit picks: the set edited, with its name and picks. */
  editing?: { file: string; name: string; picks: SurfacePick[] };
  busy: boolean;
  problem: string | null;
}

/** The colour the picked faces are drawn in. */
const PICKING_COLOUR = "#4477aa";

interface SurfacePickingOptions {
  /** The stored test surface files (surface sets). */
  testSurfaceFiles: readonly InputFileInfo[];
  /** The Site section is shown in Inputs: picking ends otherwise. */
  applies: boolean;
  /** The surroundings' geometry as the view draws it (context files and drawn blocks), whose faces are picked; null: no picker. */
  context: BufferGeometry | null;
  /** The maximum volume as the view draws it, whose facades and roofs are picked too; null: none. */
  maxVolume: BufferGeometry | null;
  origin: Point3;
  /** Picking started: another tool of the view (drawing on the ground) ends. */
  onStart: () => void;
  reloadStoredFiles: () => Promise<unknown>;
  reloadRoles: (roles: string[]) => void;
  refreshStageStatus: () => void;
}

export interface SurfacePicking {
  startPicking: () => void;
  /** Ends picking without saving. */
  cancelPicking: () => void;
  /** Edit picks of the picked set stored as *fileName*: its picks are read, then shown in the picker. */
  editPicks: (fileName: string) => Promise<void>;
  /** Renames a surface set; resolves with the refusal to show, or null. */
  renameSet: (fileName: string, setName: string) => Promise<string | null>;
  /** The picker for the view while picking; else null. */
  pickerTool: ((scene: ViewerScene) => ReactNode) | null;
}

export function useSurfacePicking({ testSurfaceFiles, applies, context, maxVolume, origin, onStart, reloadStoredFiles, reloadRoles, refreshStageStatus }: SurfacePickingOptions): SurfacePicking {
  const { token, project, onServiceProblem } = useProjectSession();
  const [picking, setPicking] = useState<PickingState | null>(null);
  const setNames: Record<string, string> = Object.fromEntries(testSurfaceFiles.map((file) => [file.name, file.shown_name ?? file.name]));
  const pickedSets = testSurfaceFiles.filter((file) => file.picked === true).map((file) => ({ file: file.name, name: file.shown_name ?? file.name }));
  const nextPickedName = () => {
    const shown = new Set(testSurfaceFiles.map((file) => (file.shown_name ?? file.name).toLowerCase()));
    let number = 1;
    while (shown.has(`picked ${number}`)) number += 1;
    return `Picked ${number}`;
  };
  const pickingApplies = picking !== null && applies;
  if (picking !== null && !pickingApplies) setPicking(null);
  const startPicking = () => {
    onStart();
    setPicking({ busy: false, problem: null });
  };
  const reportPickProblem = (error: unknown) => {
    if (!reportServiceProblem(error, onServiceProblem)) setPicking((now) => now && { ...now, busy: false, problem: failureTextOf(error) });
  };
  const editPicks = async (fileName: string) => {
    try {
      const reply = await getSurfacePicks(token, project, fileName);
      setPicking({ editing: { file: fileName, name: setNames[fileName] ?? fileName, picks: reply.picks }, busy: false, problem: null });
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);
    }
  };
  const renameSet = async (fileName: string, setName: string): Promise<string | null> => {
    try {
      await renameSurfaceSet(token, project, fileName, setName);
      await reloadStoredFiles();
      return null;
    } catch (error) {
      return reportServiceProblem(error, onServiceProblem) ? null : failureTextOf(error);
    }
  };
  const savePicks = async (picks: SurfacePick[], target: PickTarget) => {
    if (picking === null) return;
    const now = picking;
    setPicking({ ...now, busy: true, problem: null });
    try {
      if (now.editing !== undefined) {
        await pickSurfaceSet(token, project, { picks, replace: now.editing.file });
      } else if (target.kind === "add") {
        const before = await getSurfacePicks(token, project, target.file);
        await pickSurfaceSet(token, project, { picks: [...before.picks, ...picks], replace: target.file });
      } else {
        await pickSurfaceSet(token, project, { picks, name: target.name.trim() });
      }
      await reloadStoredFiles();
      reloadRoles(["test_surfaces"]);
      refreshStageStatus();
      setPicking(null);
    } catch (error) {
      reportPickProblem(error);
    }
  };
  const geometries = useMemo(() => ({ context, max_volume: maxVolume }), [context, maxVolume]);
  const pickerTool = picking === null || !pickingApplies || (context === null && maxVolume === null) ? null : (scene: ViewerScene) => (
    <ContextPicker scene={scene} origin={origin} geometries={geometries} colour={PICKING_COLOUR}
                   editing={picking.editing === undefined ? undefined : { name: picking.editing.name, picks: picking.editing.picks }}
                   pickedSets={pickedSets} newSetName={nextPickedName()} busy={picking.busy} problem={picking.problem}
                   onUse={(picks, target) => { void savePicks(picks, target); }} onCancel={() => setPicking(null)} />
  );
  return { startPicking, cancelPicking: () => setPicking(null), editPicks, renameSet, pickerTool };
}
