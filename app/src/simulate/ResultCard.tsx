// The result card in the bottom right corner of Simulate's view (simulate design, section 3), for the selected study of sun or sky: a table of
// the cases on the study's surfaces (the empty site, the maximum volume, what the study has on the site), with the mean, the reduction
// against the empty site and, with a target, the share of points at or above it; and how that loss is spread. The faces of the study's
// building have a table of their own ("The massing"), by orientation. A table without points is left out, and a result without test
// points shows no card. How the figures are calculated is in the documentation and in the project report, not here (user, 2026-12-27).
import { messages } from "../messages";
import { formattedNumber } from "../format_numbers";
import { FACING_GROUPS } from "../viewer/study_values";
import { FiguresTable } from "./FiguresTable";
import { LossSpread } from "./LossSpread";
import { ResultCardFrame } from "./ResultCardFrame";
import type { StudyCard } from "./study_card";
import { viewPercent } from "./view_study_words";

interface ResultCardProps {
  card: StudyCard;
  /** The view is coloured by the share each point keeps, and the switch to and from it. */
  whereShown: boolean;
  onShowWhere: (shown: boolean) => void;
}

export function ResultCard({ card, whereShown, onShowWhere }: ResultCardProps) {
  const { rows, loss, sunDayStep, building } = card;
  if (rows.length === 0 && building === null) return null;           // a result without test points has nothing to say
  const ofPercent = card.unit === messages.units.percent;
  const format = ofPercent ? viewPercent : formattedNumber, unit = ofPercent ? undefined : card.unit;
  const facings = building === null ? [] : FACING_GROUPS.flatMap((group) => {
    const figures = building.byFacing[group];
    return figures === null ? [] : [{ name: messages.resultFacings[group], ...figures }];
  });
  return (
    <ResultCardFrame>
      {sunDayStep > 1 && <p className="result-card-note">{messages.resultQuick(sunDayStep)}</p>}
      {rows.length > 0 && (
        <div className="result-card-block">
          {building !== null && <h3>{messages.resultSurroundings}</h3>}
          <FiguresTable title={messages.studyAccountFor} label={messages.resultSurroundings} unit={unit} format={format}
                        rows={rows.map((row) => ({ ...row, name: messages.studyStands[row.case] }))} />
          {loss !== null && <LossSpread spread={loss} stand={messages.studyStands[rows.at(-1)!.case]} whereShown={whereShown} onShowWhere={onShowWhere} />}
        </div>
      )}
      {building !== null && (
        <div className="result-card-block">
          <h3>{messages.resultBuilding[building.stand]}</h3>
          <FiguresTable title={messages.resultFacingColumn} label={messages.resultBuilding[building.stand]} unit={unit} format={format}
                        rows={[{ name: messages.resultAllFaces, ...building.figures }, ...(facings.length > 1 ? facings : [])]} />
        </div>
      )}
    </ResultCardFrame>
  );
}
