// A report in a panel over the 3D view (UX 5.6), drawn from its markdown (report_markdown.tsx), with Download beside Close: the run
// report (run_report.md, the engine's log) and the project report (outputs/project_report.ts). A report that cannot be read or
// written says so. The panel closes with its Close button or Escape, and gives the focus back to what opened it.
import { useEffect, useEffectEvent, useRef, useState, type KeyboardEvent } from "react";
import { getRunFileText, reportServiceProblem, saveBlob } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { messages } from "../messages";
import { WarningIcon } from "../settings_form/SettingField";
import { ReportMarkdown } from "./report_markdown";
import "../theme/panels.css";

export const RUN_REPORT_PATH = "run_report.md";

/** Saves *text* as a Markdown file named *fileName* through the browser's download. */
export function saveMarkdown(fileName: string, text: string) {
  saveBlob(new Blob([text], { type: "text/markdown;charset=utf-8" }), fileName);
}

interface ReportPanelProps {
  title: string;
  /** The report; null while it is read or written, or when it could not be. */
  markdown: string | null;
  /** Why there is no report; null while there is one or it is still coming. */
  problem: string | null;
  fileName: string;
  onClose: () => void;
}

export function ReportPanel({ title, markdown, problem, fileName, onClose }: ReportPanelProps) {
  const closeButton = useRef<HTMLButtonElement>(null);
  const openedFrom = useRef<Element | null>(document.activeElement);
  useEffect(() => {
    closeButton.current?.focus();
    const giveFocusBackTo = openedFrom.current as HTMLElement | null;
    return () => giveFocusBackTo?.focus?.();
  }, []);
  const closeOnEscape = (event: KeyboardEvent) => {
    if (event.key === "Escape") onClose();
  };
  return (
    <section className="run-report-panel" role="dialog" aria-label={title} onKeyDown={closeOnEscape}>
      <header className="run-report-header">
        <h2>{title}</h2>
        <div className="run-report-actions">
          {markdown !== null && (
            <button type="button" className="secondary-button" onClick={() => saveMarkdown(fileName, markdown)}>{messages.downloadReport}</button>
          )}
          <button ref={closeButton} type="button" className="secondary-button" onClick={onClose}>{messages.closePanel}</button>
        </div>
      </header>
      {problem !== null ? <p className="setting-error run-report-problem"><WarningIcon /><span>{problem}</span></p>
        : markdown === null ? <p className="run-report-problem" role="status">{messages.reportLoading}</p> : <ReportMarkdown markdown={markdown} />}
    </section>
  );
}

interface RunReportPanelProps {
  onClose: () => void;
}

/** The run report, read from the run folder. */
export function RunReportPanel({ onClose }: RunReportPanelProps) {
  const { token, project, onServiceProblem } = useProjectSession();
  const [report, setReport] = useState<string | null>(null);
  const [unreadable, setUnreadable] = useState(false);
  const reportProblem = useEffectEvent((error: unknown) => onServiceProblem(error));
  useEffect(() => {
    let stale = false;
    getRunFileText(token, project, RUN_REPORT_PATH).then((text) => { if (!stale) setReport(text); }).catch((error) => {
      if (stale) return;
      reportServiceProblem(error, reportProblem);
      setUnreadable(true);
    });
    return () => {
      stale = true;
    };
  }, [token, project]);
  return <ReportPanel title={messages.runReportTitle} markdown={report} problem={unreadable ? messages.runReportUnreadable : null}
                      fileName={RUN_REPORT_PATH} onClose={onClose} />;
}

/** The project report, written when the panel opens by *write*, and again when *revision* changes (a run ended, a stage changed):
 *  the one shown stays until the new one is written. */
export function ProjectReportPanel({ write, onClose, revision = "" }: { write: () => Promise<string>; onClose: () => void; revision?: string }) {
  const { project, onServiceProblem } = useProjectSession();
  const [report, setReport] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const writeReport = useEffectEvent(write);
  const reportProblem = useEffectEvent((error: unknown) => onServiceProblem(error));
  useEffect(() => {
    let stale = false;
    writeReport().then((text) => { if (!stale) setReport(text); }).catch((error) => {
      if (stale) return;
      reportServiceProblem(error, reportProblem);
      setFailed(true);
    });
    return () => {
      stale = true;
    };
  }, [project, revision]);
  return <ReportPanel title={messages.projectReportLink} markdown={report} problem={failed ? messages.reportUnwritable : null}
                      fileName={`${project} report.md`} onClose={onClose} />;
}
