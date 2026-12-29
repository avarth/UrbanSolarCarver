// The tools that draw in the 3D view while Inputs is open.
//
// There are six: the sites, the context blocks, the test surfaces drawn on the
// ground, the picking of test surfaces, the alignment of the base image, and the
// painting of distant features. One works at a time, so starting one ends the
// others. A tool works only while its section is open. A run ends every tool
// except the picking.
import type { ReactNode } from "react";
import type { BufferGeometry } from "three";
import type { ProjectDetail } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import type { InputsSection } from "../stages";
import { SiteEditor } from "../sites/SiteEditor";
import { useViewFeaturesEditor, type ViewFeaturesEditor } from "../view_features/use_view_features_editor";
import type { ViewerScene } from "../viewer/scene";
import type { Hemisphere } from "../viewer/sky_dome";
import type { BaseImageState } from "./use_base_image";
import { useBaseImageTool, type BaseImageTool } from "./use_base_image_tool";
import { useGroundSurfaces, type GroundTool } from "./use_ground_surfaces";
import type { InputFiles } from "./use_input_files";
import { useSiteEditing, type SiteEditing } from "./use_site_editing";
import { useSurfacePicking, type SurfacePicking } from "./use_surface_picking";
import type { WorkspaceViewFeatures } from "./use_workspace_view_features";

interface InputsToolsOptions {
  project: ProjectDetail;
  /** Section of Inputs that shows. Null in the other modes. */
  section: InputsSection | null;
  disabledReason: string | null;
  inputFiles: InputFiles;
  /** Context files and drawn blocks together. */
  context: BufferGeometry | null;
  northDegrees: number;
  baseImage: BaseImageState;
  viewFeatures: WorkspaceViewFeatures;
  hemisphere: Hemisphere | null;
  /** In metres above the base of the maximum volume. */
  defaultEyeHeight: number;
  /** Reads the stored test surface files again. */
  reloadStoredFiles: () => Promise<unknown>;
  refreshStageStatus: () => void;
  onSitesImported: () => void;
}

export interface InputsTools {
  siteEditing: SiteEditing;
  surfacePicking: SurfacePicking;
  viewFeaturesEditor: ViewFeaturesEditor;
  baseImageTool: BaseImageTool;
  startGround: (tool: GroundTool) => void;
  /** The tool drawn over the view. Null if none is on. */
  sceneTool: ((scene: ViewerScene) => ReactNode) | null;
}

export function useInputsTools(options: InputsToolsOptions): InputsTools {
  const { token, project: projectName, onServiceProblem } = useProjectSession();
  const { project, section, disabledReason, inputFiles, context, northDegrees, baseImage, viewFeatures, reloadStoredFiles, refreshStageStatus } = options;
  const { files, sites: siteInput, contextBlocks, origin, reloadRoles } = inputFiles;
  const maxVolume = inputFiles.meshes.max_volume.geometry, terrain = inputFiles.meshes.terrain.geometry;
  const siteToolsWork = section === "site" && disabledReason === null;

  const siteEditing = useSiteEditing({
    siteInput, contextBlocks, files, origin, contextGeometry: context, terrain, disabledReason, toolsOpen: siteToolsWork,
    carvedFurther: (project.carving_chain ?? []).length > 0, onImported: options.onSitesImported,
  });
  const { siteTool, setSiteTool, blockTool, setBlockTool } = siteEditing;
  const ground = useGroundSurfaces({
    token, project: projectName, sets: files.test_surfaces, onServiceProblem,
    onSaved: async () => {
      await reloadStoredFiles();
      reloadRoles(["test_surfaces"]);
      refreshStageStatus();
    },
  });
  const editedSetIsGone = ground.editedFile !== null && !files.test_surfaces.some((file) => file.name === ground.editedFile);
  if (ground.tool !== null && (!siteToolsWork || siteTool !== null || blockTool !== null || editedSetIsGone)) ground.end();
  // A run in progress does not end the picking.
  const surfacePicking = useSurfacePicking({
    testSurfaceFiles: files.test_surfaces, applies: section === "site", context, maxVolume, origin,
    onStart: () => ground.end(), reloadStoredFiles, reloadRoles, refreshStageStatus,
  });

  const endSiteTools = () => {
    setSiteTool(null);
    setBlockTool(null);
    surfacePicking.cancelPicking();
  };
  const startGround = (tool: GroundTool) => {
    endSiteTools();
    ground.start(tool);
  };
  const siteSectionToolOn = siteTool !== null || blockTool !== null || ground.tool !== null || surfacePicking.pickerTool !== null;
  const endSiteSectionTools = () => {
    endSiteTools();
    ground.end();
  };
  const viewFeaturesEditor = useViewFeaturesEditor({
    features: viewFeatures.viewFeatures, activeId: viewFeatures.activeViewFeatureId ?? viewFeatures.viewFeatures.features[0]?.id ?? null,
    onActivate: viewFeatures.setActiveViewFeatureId, geometry: { maxVolume, context, terrain }, north: northDegrees, hemisphere: options.hemisphere,
    defaultEyeHeightM: options.defaultEyeHeight, disabledReason, open: viewFeatures.viewFeaturesOpen,
    otherToolOn: siteSectionToolOn, endOtherTools: endSiteSectionTools,
  });
  const baseImageTool = useBaseImageTool({
    baseImage, open: section === "base_image" && disabledReason === null, origin, northDeg: northDegrees,
    otherToolOn: siteSectionToolOn || viewFeaturesEditor.toolOn,
    endOtherTools: () => {
      endSiteSectionTools();
      viewFeaturesEditor.toLook();
    },
    snapTo: { maxVolume, context, sites: siteInput.sites, blocks: contextBlocks.blocks },
  });

  const groundTool = ground.editorTool;
  const groundEditor = groundTool === null ? null : (scene: ViewerScene) => (
    <SiteEditor scene={scene} origin={origin} sites={ground.site ? [ground.site] : []} snapSites={[...siteInput.sites, ...contextBlocks.blocks]}
                tool={groundTool} level={ground.site ? ground.site.points[0][2] : siteEditing.siteLevel} newSiteName={ground.newName} onFinishDrawing={ground.finishDrawing}
                onChangeSite={(_, site) => ground.change(site)} onClose={ground.close} onDrawHole={ground.startHole}
                onUndo={ground.undo} onRedo={ground.redo} canUndo={ground.canUndo} canRedo={ground.canRedo} refusal={ground.refusal} flatElevation />
  );
  const siteSectionEditor = siteToolsWork ? groundEditor ?? siteEditing.siteEditor ?? siteEditing.sitePicker : null;
  const paintingBar = viewFeaturesEditor.bar === null ? null : () => viewFeaturesEditor.bar;
  return {
    siteEditing, surfacePicking, viewFeaturesEditor, baseImageTool, startGround,
    sceneTool: surfacePicking.pickerTool ?? baseImageTool.aligner ?? siteEditing.blockEditor ?? siteSectionEditor ?? paintingBar,
  };
}
