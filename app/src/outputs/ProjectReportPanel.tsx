// The project report over the 3D view, written when the panel opens and again when a run ends or a stage changes; the one shown stays
// until the new one is written. It is drawn in a frame of its own, as the file that Download saves, with scripts off.
import { useEffect, useEffectEvent, useState } from "react";
import { reportServiceProblem, saveBlob } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { messages } from "../messages";
import { ReportPanel } from "../steps/RunReportPanel";

interface ProjectReportPanelProps {
  /** Writes the report: an HTML document. */
  write: () => Promise<string>;
  onClose: () => void;
  /** Changes when the report has to be written again. */
  revision?: string;
}

export function ProjectReportPanel({ write, onClose, revision = "" }: ProjectReportPanelProps) {
  const { project, onServiceProblem } = useProjectSession();
  const [report, setReport] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const writeReport = useEffectEvent(write);
  const reportProblem = useEffectEvent((error: unknown) => onServiceProblem(error));
  useEffect(() => {
    let stale = false;
    writeReport().then((html) => { if (!stale) setReport(html); }).catch((error) => {
      if (stale) return;
      reportServiceProblem(error, reportProblem);
      setFailed(true);
    });
    return () => { stale = true; };
  }, [project, revision]);
  const closeOnEscape = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
  return (
    <ReportPanel title={messages.projectReportTitle} onClose={onClose}
                 problem={report === null && failed ? messages.reportUnwritable : null}
                 onDownload={report === null ? null : () => saveBlob(new Blob([report], { type: "text/html;charset=utf-8" }), `${project} report.html`)}>
      {report !== null && (
        // allow-same-origin lets this page hear Escape in the frame; without allow-scripts nothing in the document runs
        <iframe className="project-report-frame" title={messages.projectReportTitle} sandbox="allow-same-origin" srcDoc={report}
                onLoad={(event) => event.currentTarget.contentDocument?.addEventListener("keydown", closeOnEscape)} />
      )}
    </ReportPanel>
  );
}
