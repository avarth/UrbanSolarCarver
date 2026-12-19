// A report in a panel over the 3D view (UX 5.6), with Download beside Close: the frame both reports share, and the run report
// (run_report.md, the engine's log), drawn from its markdown (report_markdown.tsx). The project report is
// outputs/ProjectReportPanel.tsx. A report that cannot be read or written says so. The panel closes with its Close button or Escape,
// and gives the focus back to what opened it.
import { useEffect, useEffectEvent, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { getRunFileText, reportServiceProblem, saveBlob } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { messages } from "../messages";
import { WarningIcon } from "../settings_form/SettingField";
import { ReportMarkdown } from "./report_markdown";
import "../theme/panels.css";

export const RUN_REPORT_PATH = "run_report.md";

interface ReportPanelProps {
  title: string;
  /** Why there is no report; null while there is one or it is still coming. */
  problem: string | null;
  /** Saves the report; null while there is none to save. */
  onDownload: (() => void) | null;
  /** What Download is called where a report has more than one file. */
  downloadLabel?: string;
  /** Other buttons, before Download. */
  actions?: ReactNode;
  onClose: () => void;
  /** The report; nothing while it is read or written. */
  children: ReactNode;
}

export function ReportPanel({ title, problem, onDownload, downloadLabel = messages.downloadReport, actions = null, onClose, children }: ReportPanelProps) {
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
          {onDownload !== null && actions}
          {onDownload !== null && (
            <button type="button" className="secondary-button" onClick={onDownload}>{downloadLabel}</button>
          )}
          <button ref={closeButton} type="button" className="secondary-button" onClick={onClose}>{messages.closePanel}</button>
        </div>
      </header>
      {problem !== null ? <p className="setting-error run-report-problem"><WarningIcon /><span>{problem}</span></p>
        : onDownload === null ? <p className="run-report-problem" role="status">{messages.reportLoading}</p> : children}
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
  return (
    <ReportPanel title={messages.runReportTitle} problem={unreadable ? messages.runReportUnreadable : null} onClose={onClose}
                 onDownload={report === null ? null : () => saveBlob(new Blob([report], { type: "text/markdown;charset=utf-8" }), RUN_REPORT_PATH)}>
      {report !== null && <ReportMarkdown markdown={report} />}
    </ReportPanel>
  );
}
