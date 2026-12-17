// Outputs' reports, under the files: the project report (always: it says what is not built yet) and the run report (once a part was
// built, as the Envelope step's link). Each opens in the report panel over the view, which downloads it.
import { useId } from "react";
import { messages } from "../messages";

interface ReportsGroupProps {
  hasRunReport: boolean;
  onOpenProjectReport: () => void;
  onOpenRunReport: () => void;
}

export function ReportsGroup({ hasRunReport, onOpenProjectReport, onOpenRunReport }: ReportsGroupProps) {
  const titleId = useId();
  return (
    <section className="export-step" aria-labelledby={titleId}>
      <h3 id={titleId} className="export-reports-title">{messages.reportsTitle}</h3>
      <ul className="report-list">
        <li>
          <button type="button" className="link-button" onClick={onOpenProjectReport}>{messages.projectReportLink}</button>
          <span className="report-note">{messages.projectReportNote}</span>
        </li>
        {hasRunReport && (
          <li>
            <button type="button" className="link-button" onClick={onOpenRunReport}>{messages.runReportLink}</button>
            <span className="report-note">{messages.runReportNote}</span>
          </li>
        )}
      </ul>
    </section>
  );
}
