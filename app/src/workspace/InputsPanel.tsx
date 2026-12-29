// The panel of Inputs: Location, Base image, Site and Distant features.
//
// The panel stays in the page while another mode shows, so its scroll and its
// folds are kept.
import type { ReactNode, Ref } from "react";
import type { CriterionEntry, ProjectDetail } from "../api_client/client";
import { northSettingFromImage } from "../base_image/alignment";
import { BaseImageBox } from "../base_image/BaseImageBox";
import type { RemoveInputFile } from "../common/InputBox";
import { SurfaceSetsBox } from "../common/SurfaceSetsBox";
import { messages } from "../messages";
import type { SettingsForm } from "../settings_form/form_state";
import { INPUTS_SECTIONS, type InputsSection } from "../stages";
import { boundsOf } from "../steps/input_meshes";
import { carvedByNote, InputsStep } from "../steps/InputsStep";
import { ViewFeaturesPane } from "../view_features/ViewFeaturesPane";
import { StepAccordion, type AccordionStep } from "./StepAccordion";
import { inputsSectionMark, inputsSectionSummary, type InputsExtras, type ProjectViewState } from "./step_summaries";
import type { BaseImageState } from "./use_base_image";
import type { InputFiles } from "./use_input_files";
import type { InputsTools } from "./use_inputs_tools";
import type { InspectPromptState } from "./use_inspect_prompt";
import type { Navigation } from "./use_navigation";
import type { WorkspaceViewFeatures } from "./use_workspace_view_features";

interface InputsPanelProps {
  panelRef: Ref<HTMLElement>;
  checkGeometryRef: Ref<HTMLButtonElement>;
  isShown: boolean;
  project: ProjectDetail;
  navigation: Navigation;
  inputFiles: InputFiles;
  inputsBounds: ReturnType<typeof boundsOf>;
  tools: InputsTools;
  baseImage: BaseImageState;
  northDegrees: number;
  viewFeatures: WorkspaceViewFeatures;
  criteria: CriterionEntry[];
  sharedForm: SettingsForm;
  locationSection: ReactNode;
  inspectPrompt: InspectPromptState;
  viewState: ProjectViewState;
  /** Why the inputs cannot change. Null if they can. */
  disabledReason: string | null;
  inputChangesNotice: ReactNode;
  /** Null if the last save did not fail. */
  saveFailureNotice: ReactNode;
  /** Opens the check of the geometry. Without it the panel has no button for it. */
  onGoToInspect?: () => void;
}

export function InputsPanel({ panelRef, checkGeometryRef, ...props }: InputsPanelProps) {
  const { isShown, navigation, inputFiles, tools, baseImage, northDegrees, viewFeatures, criteria, viewState, disabledReason } = props;
  const { files, meshes, contextBlocks, weather, addFiles, removeFile } = inputFiles;
  const { siteEditing, surfacePicking, startGround } = tools;
  const carvingChain = props.project.carving_chain ?? [];

  const removeSurfaceSet: RemoveInputFile = async (role, fileName, dropTargetPicks) => {
    const problem = await removeFile(role, fileName, dropTargetPicks);
    if (dropTargetPicks === true && problem === null) viewFeatures.viewFeaturePicks.refresh();
    return problem;
  };
  const criteriaTargeting = (fileName: string) => criteria.filter((entry) => (entry.view_target_files ?? []).includes(fileName)).map((entry) => entry.name);
  const hasSurfacesToPick = files.context.length > 0 || contextBlocks.blocks.length > 0 || meshes.max_volume.geometry !== null;
  const testSurfacesBox = (
    <>
    <SurfaceSetsBox files={files.test_surfaces} onAddFiles={addFiles} onRemoveFile={removeSurfaceSet} targetedBy={criteriaTargeting} disabledReason={disabledReason}
                    drawingProblems={meshes.test_surfaces.drawingProblems} onPickFromSurroundings={hasSurfacesToPick && isShown ? surfacePicking.startPicking : undefined}
                    onRenameSet={surfacePicking.renameSet} onEditPicks={(fileName) => { void surfacePicking.editPicks(fileName); }}
                    onDraw={isShown ? () => startGround({ kind: "draw" }) : undefined}
                    onEditOutline={isShown ? (fileName) => startGround({ kind: "edit", file: fileName }) : undefined} />
    {props.inspectPrompt.prompt(files.test_surfaces)}
    </>
  );
  // The stored turn of the image stays the same, so the image does not move.
  const useImageNorth = () => {
    if (baseImage.alignment === null) return;
    props.sharedForm.dispatch({ type: "values_changed", values: { north_deg: northSettingFromImage(baseImage.alignment) } });
  };

  const content: Record<InputsSection, ReactNode> = {
    location: props.locationSection,
    site: (
      <InputsStep files={files} inputsBounds={props.inputsBounds} onAddFiles={addFiles} testSurfacesBox={testSurfacesBox}
                  onRemoveFile={removeFile} disabledReason={disabledReason} maxVolumeNote={carvedByNote(carvingChain)}
                  maxVolumeBox={siteEditing.maxVolumeBox} maxVolumeFooter={siteEditing.maxVolumeFooter} removedFiles={inputFiles.removedFiles}
                  contextExtraAction={siteEditing.drawBlockButton} contextFooter={siteEditing.contextBlocksList}
                  drawingProblems={{ max_volume: meshes.max_volume.drawingProblems, context: meshes.context.drawingProblems, terrain: meshes.terrain.drawingProblems }} />
    ),
    base_image: (
      <BaseImageBox state={baseImage} northDeg={northDegrees} disabledReason={disabledReason} activeTool={tools.baseImageTool.kind}
                    onStartTool={tools.baseImageTool.start} onUseImageNorth={useImageNorth} />
    ),
    distant_features: <ViewFeaturesPane {...tools.viewFeaturesEditor.pane} criteria={criteria} />,
  };
  const extras: InputsExtras = {
    site: { location: weather.site.location, place: files.weather.length > 0 ? weather.location : null },
    baseImageName: baseImage.info?.file_name ?? null,
    featureCount: viewFeatures.viewFeatures.features.length,
  };
  const sections: AccordionStep<InputsSection>[] = INPUTS_SECTIONS.map((section) => ({
    name: section,
    title: messages.inputsSectionTitles[section],
    summary: inputsSectionSummary(section, viewState, extras),
    mark: inputsSectionMark(section, viewState, extras),
    notUsableYet: null,
    content: content[section],
  }));
  const pinnedAction = (
    <>
      {props.saveFailureNotice}
      {props.onGoToInspect !== undefined && (
        <button ref={checkGeometryRef} type="button" className="secondary-button" onClick={props.onGoToInspect}>{messages.checkGeometry}</button>
      )}
    </>
  );
  return (
    <aside ref={panelRef} className="workspace-panel inputs-panel" aria-label={messages.workspaceModes.inputs} hidden={!isShown}
           onScrollCapture={navigation.keepInputsScroll}>
      {props.inputChangesNotice}
      <StepAccordion steps={sections} openStep={navigation.inputsSection} onOpenStep={navigation.openInputsSection} pinnedAction={pinnedAction} />
    </aside>
  );
}
