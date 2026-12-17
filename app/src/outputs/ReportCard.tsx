// Outputs' report card, between the 3D models and the other files: the project report, with the last run's figures at its end. It
// opens in the report panel over the view, or downloads straight away.
import { useId } from "react";
import { messages } from "../messages";

interface ReportCardProps {
  onOpen: () => void;
  onDownload: () => void;
}

export function ReportCard({ onOpen, onDownload }: ReportCardProps) {
  const titleId = useId();
  return (
    <section className="output-card" aria-labelledby={titleId}>
      <h3 id={titleId} className="output-card-title">{messages.reportCardTitle}</h3>
      <p className="output-card-note">{messages.reportCardNote}</p>
      <div className="output-card-actions">
        <button type="button" className="secondary-button" onClick={onOpen}>{messages.openReport}</button>
        <button type="button" className="secondary-button" onClick={onDownload}>{messages.downloadReport}</button>
      </div>
    </section>
  );
}
