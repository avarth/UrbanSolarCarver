// A bar of a whole in parts, each as wide as its share, with a key under it that names them in words. The colours are the classes
// volume-bar-part-<className> of theme/panels.css. The caller leaves out the parts too small to name.
import "../theme/panels.css";

export interface SharePart {
  className: string;
  /** 0 to 1. */
  share: number;
  /** The part's name and share, as the key has it. */
  text: string;
}

export function ShareBar({ parts, label }: { parts: readonly SharePart[]; label: string }) {
  return (
    <>
      <span className="volume-bar" role="img" aria-label={label}>
        {parts.map(({ className, share }) => <span key={className} className={`volume-bar-part volume-bar-part-${className}`} style={{ flexGrow: share }} />)}
      </span>
      <span className="volume-bar-key" aria-hidden="true">
        {parts.map(({ className, text }) => (
          <span key={className} className="volume-bar-key-part">
            <span className={`volume-bar-swatch volume-bar-part-${className}`} />
            {text}
          </span>
        ))}
      </span>
    </>
  );
}
