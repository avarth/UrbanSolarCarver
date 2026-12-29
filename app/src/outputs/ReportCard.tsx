// The Report card of Outputs: the view its 3D pictures are taken from, and the button that writes it. The report is written only when it is
// asked for (decided 2026-12-27) and kept while the project is open, so it can be opened again as it was.
import { useId } from "react";
import { messages } from "../messages";
import { SettingTooltip } from "../settings_form/SettingTooltip";

export interface ReportCardProps {
  /** The side the pictures are seen from, in words, and whether that is a view the user chose. */
  view: { words: string; chosen: boolean };
  /** Takes the 3D view on screen for the pictures; null while there is no 3D view. */
  onUseCurrentView: (() => void) | null;
  onResetView: () => void;
  /** When the report kept was written; null while there is none. */
  writtenAt: Date | null;
  writing: boolean;
  /** Why no report can be written now; null when one can. */
  disabledReason: string | null;
  onGenerate: () => void;
  onOpen: () => void;
}

export function ReportCard({ view, onUseCurrentView, onResetView, writtenAt, writing, disabledReason, onGenerate, onOpen }: ReportCardProps) {
  const titleId = useId(), reasonId = useId(), viewId = useId();
  const reason = writing ? null : disabledReason;
  return (
    <section className="output-card" aria-labelledby={titleId}>
      <h3 id={titleId} className="output-card-title">{messages.projectReportTitle}</h3>
      <div className="report-view">
        <div className="setting-label-row">
          <span id={viewId}>{messages.reportViewLabel}</span>
          <SettingTooltip settingLabel={messages.reportViewLabel} help={messages.reportViewHelp} />
        </div>
        <span className="report-view-words">{view.chosen ? view.words : messages.reportViewStandard(view.words)}</span>
        <div className="report-view-actions" role="group" aria-labelledby={viewId}>
          <button type="button" className="secondary-button" disabled={onUseCurrentView === null} onClick={onUseCurrentView ?? undefined}>{messages.useCurrentView}</button>
          {view.chosen && <button type="button" className="secondary-button" onClick={onResetView}>{messages.resetReportView}</button>}
        </div>
      </div>
      {reason !== null && <p id={reasonId} className="step-reason">{reason}</p>}
      <div className="report-view-actions">
        {writtenAt !== null && <button type="button" className="primary-button" onClick={onOpen}>{messages.openReport}</button>}
        <button type="button" className={writtenAt === null ? "primary-button" : "secondary-button"} disabled={writing || reason !== null}
                aria-describedby={reason === null ? undefined : reasonId} onClick={onGenerate}>
          {writing ? messages.reportLoading : writtenAt === null ? messages.generateReport : messages.generateReportAgain}
        </button>
      </div>
      {writtenAt !== null && !writing && <p className="step-reason">{messages.reportWrittenAt(writtenAt.toTimeString().slice(0, 5))}</p>}
    </section>
  );
}
