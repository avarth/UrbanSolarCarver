// What a criterion's carving gives, under "With current settings" in its Carving rule section: the same block for every kind of criterion.
// A row has a name, a large figure at its right, which is always what the carving gives, and short notes under them. The Volume row, which
// every kind has, adds a bar of the maximum volume in parts: what the criterion kept, what its rule and its slope limit removed, and what
// the criteria before it removed. A part whose share reads 0.0 % is neither drawn nor named.
import type { ReactNode } from "react";
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { Subheading } from "../settings_form/Subheading";
import type { VolumeFigures, VolumeParts } from "./volume_figures";
import "../theme/panels.css";

const words = messages.resultBlock;

/** A share (0 to 1) as the block writes it, with one decimal: "28.0 %". */
export const blockShareText = (share: number) => formatNumber(share * 100, messages.units.percent, 1);

export function ResultBlock({ children }: { children: ReactNode }) {
  return (
    <div className="result-block">
      <Subheading className="result-block-heading">{words.heading}</Subheading>
      {children}
    </div>
  );
}

interface ResultRowProps {
  name: string;
  /** What the carving gives, already written with its unit. */
  figure: string;
  /** Short lines under the name and the figure, in order. */
  notes: readonly string[];
  /** The "i" beside the name, which holds the definition. */
  help?: ReactNode;
  /** What the row draws under its notes (the volume's bar). */
  children?: ReactNode;
}

export function ResultRow({ name, figure, notes, help, children }: ResultRowProps) {
  return (
    <div className="result-row">
      <span className="result-row-name">{name}</span>
      {help}
      <span className="result-row-figure">{figure}</span>
      {notes.map((note) => <span key={note} className="result-row-note">{note}</span>)}
      {children}
    </div>
  );
}

// The parts of the bar from left to right, each with the end of its class name and its words in the key.
const BAR_PARTS: readonly { part: keyof VolumeParts; className: string; text: (shareText: string) => string }[] = [
  { part: "kept", className: "kept", text: words.volumeParts.kept },
  { part: "removedByRule", className: "rule", text: words.volumeParts.removedByRule },
  { part: "removedBySlopeLimit", className: "slope", text: words.volumeParts.removedBySlopeLimit },
  { part: "removedByEarlierCriteria", className: "earlier", text: words.volumeParts.removedByEarlierCriteria },
];

/** Whether a share reads as none in the block: "0.0 %". */
const readsAsNone = (share: number) => blockShareText(share) === blockShareText(0);

/**
 * The volume a criterion leaves: its share of the maximum volume, of what the earlier criteria left, and the bar of the maximum volume.
 * A criterion that received the whole maximum volume (the first of the chain, or one after criteria that removed nothing) has one share
 * to give. That is read from the figures themselves, which are the carving's, not from the criterion's place in the list today.
 */
export function VolumeRow({ figures }: { figures: VolumeFigures }) {
  const shown = BAR_PARTS.map(({ part, className, text }) => ({ className, share: figures.parts[part], text: text(blockShareText(figures.parts[part])) }))
    .filter(({ share }) => !readsAsNone(share));
  const note = readsAsNone(figures.parts.removedByEarlierCriteria) ? words.ofMaximumVolume : words.ofMaximumVolumeAndReceived(blockShareText(figures.volumeOfReceived));
  return (
    <ResultRow name={words.volume} figure={blockShareText(figures.volume)} notes={[note]}>
      <span className="volume-bar" role="img" aria-label={words.volumeBarLabel(shown.map(({ text }) => text))}>
        {shown.map(({ className, share }) => <span key={className} className={`volume-bar-part volume-bar-part-${className}`} style={{ flexGrow: share }} />)}
      </span>
      <span className="volume-bar-key" aria-hidden="true">
        {shown.map(({ className, text }) => (
          <span key={className} className="volume-bar-key-part">
            <span className={`volume-bar-swatch volume-bar-part-${className}`} />
            {text}
          </span>
        ))}
      </span>
    </ResultRow>
  );
}
