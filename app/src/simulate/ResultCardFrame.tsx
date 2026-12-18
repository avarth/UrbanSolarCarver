// The frame of the result card in the bottom right corner of Simulate's view: its title bar, which minimises it, over the content that
// the card of the selected study gives (ResultCard for a study of sun and sky, ViewResultCard for one of views).
import { useState, type ReactNode } from "react";
import { messages } from "../messages";

export function ResultCardFrame({ className = "", children }: { className?: string; children: ReactNode }) {
  const [minimised, setMinimised] = useState(false);
  const toggleLabel = minimised ? messages.resultCardShow : messages.resultCardMinimise;
  return (
    <section className={`viewer-overlay result-card${className === "" ? "" : ` ${className}`}${minimised ? " result-card-minimised" : ""}`} aria-label={messages.resultCard}>
      <div className="result-card-header">
        <span className="result-card-title">{messages.resultCard}</span>
        <button type="button" className="result-card-toggle" aria-expanded={!minimised} aria-label={toggleLabel} title={toggleLabel}
                onClick={() => setMinimised(!minimised)}>
          <span aria-hidden="true">{minimised ? "+" : "\u2212"}</span>
        </button>
      </div>
      {!minimised && children}
    </section>
  );
}
