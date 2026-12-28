// The project report over the 3D view, as it was written when the user asked for it (ReportCard.tsx). It is drawn in a frame of its own, as the HTML file saved, with scripts off.
// The browser prints that frame, also to a PDF; the Word file is made from the same document (report_docx.ts).
import { useRef, useState } from "react";
import { saveBlob } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { messages } from "../messages";
import { ReportPanel } from "../steps/RunReportPanel";
import { reportDocx } from "./report_docx";

/** Goes to the heading a link of the report's contents names. The document in the frame has the app's address, so the browser would open
 *  the app there instead. */
function followContents(event: MouseEvent): void {
  const link = (event.target as Element).closest<HTMLAnchorElement>('a[href^="#"]');
  if (link === null) return;
  event.preventDefault();
  link.ownerDocument.getElementById(link.getAttribute("href")!.slice(1))?.scrollIntoView();
}

interface ProjectReportPanelProps {
  /** The report, an HTML document; null while it is written. */
  report: string | null;
  /** It could not be written. */
  failed: boolean;
  onClose: () => void;
}

export function ProjectReportPanel({ report, failed, onClose }: ProjectReportPanelProps) {
  const { project } = useProjectSession();
  const frame = useRef<HTMLIFrameElement>(null);
  const [word, setWord] = useState<"idle" | "writing" | "failed">("idle");
  const saveWord = async (html: string) => {
    setWord("writing");
    try {
      saveBlob(await reportDocx(html), `${project} report.docx`);
      setWord("idle");
    } catch {
      setWord("failed");
    }
  };
  const closeOnEscape = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
  return (
    <ReportPanel title={messages.projectReportTitle} onClose={onClose}
                 problem={report === null && failed ? messages.reportUnwritable : null}
                 onDownload={report === null ? null : () => saveBlob(new Blob([report], { type: "text/html;charset=utf-8" }), `${project} report.html`)}
                 downloadLabel={messages.downloadReportHtml}
                 actions={report !== null && (
                   <>
                     {word === "failed" && <span className="setting-error" role="alert">{messages.reportWordFailed}</span>}
                     <button type="button" className="secondary-button" onClick={() => frame.current?.contentWindow?.print()}>{messages.printReport}</button>
                     <button type="button" className="secondary-button" disabled={word === "writing"} onClick={() => void saveWord(report)}>{messages.downloadReportWord}</button>
                   </>
                 )}>
      {report !== null && (
        // allow-same-origin lets this page hear Escape in the frame; allow-modals lets it open the print dialog; without allow-scripts nothing in the
        // document runs
        <iframe ref={frame} className="project-report-frame" title={messages.projectReportTitle} sandbox="allow-same-origin allow-modals" srcDoc={report}
                onLoad={(event) => {
                  event.currentTarget.contentDocument?.addEventListener("keydown", closeOnEscape);
                  event.currentTarget.contentDocument?.addEventListener("click", followContents);
                }} />
      )}
    </ReportPanel>
  );
}
