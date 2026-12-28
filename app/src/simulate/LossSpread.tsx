// How the loss is spread over a study's surfaces, under the table of its result card: a mean can hide a few places that lose a lot. A bar
// of the surface in parts, and the button that shows where its first part is: the view keeps the colour of those points and greys the others.
import { ShareBar } from "../common/ShareBar";
import { messages } from "../messages";
import { SMALLEST_NAMED_SHARE, type LossSpread as Spread } from "../viewer/study_values";
import { viewPercent } from "./view_study_words";

const PARTS: readonly { part: keyof Spread; className: string }[] = [
  { part: "large", className: "loss-large" },
  { part: "some", className: "loss-some" },
  { part: "unaffected", className: "loss-none" },
  { part: "nothingBefore", className: "earlier" },
];

/** *stand*: what the study has on the site, in words. */
export function LossSpread({ spread, stand, whereShown, onShowWhere }: { spread: Spread; stand: string; whereShown: boolean; onShowWhere: (shown: boolean) => void }) {
  const words = messages.lossSpread;
  const shown = PARTS.filter(({ part }) => spread[part] >= SMALLEST_NAMED_SHARE)
    .map(({ part, className }) => ({ className, share: spread[part], text: words[part](viewPercent(spread[part] * 100)) }));
  if (spread.nothingBefore === 1) return null;       // nothing to lose anywhere
  return (
    <div className="loss-spread">
      <h3>{words.heading(stand)}</h3>
      <ShareBar parts={shown} label={words.barLabel(shown.map(({ text }) => text))} />
      {spread.large >= SMALLEST_NAMED_SHARE && (
        <button type="button" className="secondary-button loss-spread-where" aria-pressed={whereShown} onClick={() => onShowWhere(!whereShown)}>{words.showWhere}</button>
      )}
    </div>
  );
}
