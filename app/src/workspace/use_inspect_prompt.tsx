// The prompt to check face directions in Inspect (InspectPrompt), shown under the test surfaces box after the first test surface file
// is imported while the project has not answered it. Open Inspect goes to Inspect and selects that file there once Inspect has read
// its files (useSelectPromptedFile); Not now only closes it. Either answer is stored in the project, so the prompt is not shown again.
import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { markInspectPromptAnswered, reportServiceProblem, type InputFileInfo, type ProjectDetail } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { InspectPrompt } from "../inspect/InspectPrompt";
import type { InspectionHook } from "../inspect/use_inspection";

export interface InspectPromptState {
  /** A test surface file was added: the prompt names the first one while it is not answered. */
  offerFor: (fileName: string) => void;
  /** The prompt, naming its file by its shown name among the stored test surface files; false when it is not shown. */
  prompt: (testSurfaceFiles: readonly InputFileInfo[]) => ReactNode;
  /** The file Open Inspect asked to select, until Inspect has selected it. */
  fileToSelectRef: RefObject<string | null>;
}

/** *onGoToInspect* absent: no prompt. */
export function useInspectPrompt(project: ProjectDetail, onGoToInspect?: () => void): InspectPromptState {
  const { token, onServiceProblem } = useProjectSession();
  const [inspectPromptAnswered, setInspectPromptAnswered] = useState(project.inspect_prompt_answered ?? false);
  const [inspectPromptFile, setInspectPromptFile] = useState<string | null>(null);
  const fileToSelectRef = useRef<string | null>(null);
  const offerFor = (fileName: string) => setInspectPromptFile((shown) => shown ?? fileName);
  const inspectPromptShown = onGoToInspect !== undefined && !inspectPromptAnswered && inspectPromptFile !== null;
  const answerInspectPrompt = (openInspect: boolean) => {
    if (openInspect) {
      fileToSelectRef.current = inspectPromptFile;
      onGoToInspect?.();
    }
    setInspectPromptAnswered(true);
    setInspectPromptFile(null);
    markInspectPromptAnswered(token, project.name).catch((error: unknown) => reportServiceProblem(error, onServiceProblem));
  };
  const prompt = (testSurfaceFiles: readonly InputFileInfo[]) => inspectPromptShown && (
    <InspectPrompt fileName={testSurfaceFiles.find((file) => file.name === inspectPromptFile)?.shown_name ?? inspectPromptFile}
                   onOpenInspect={() => answerInspectPrompt(true)} onNotNow={() => answerInspectPrompt(false)} />
  );
  return { offerFor, prompt, fileToSelectRef };
}

/** Open Inspect on the prompt selects the file once Inspect has read the files (it reads them only when it opens). */
export function useSelectPromptedFile(fileToSelectRef: RefObject<string | null>, inspecting: boolean, inspection: InspectionHook) {
  useEffect(() => {
    const wanted = fileToSelectRef.current;
    if (!inspecting || wanted === null || inspection.reply === null) return;
    fileToSelectRef.current = null;
    const file = inspection.reply.files.find((candidate) => candidate.role === "test_surfaces" && candidate.file_name === wanted);
    if (file !== undefined && inspection.selected !== file) inspection.select(file);
  }, [fileToSelectRef, inspecting, inspection]);
}
