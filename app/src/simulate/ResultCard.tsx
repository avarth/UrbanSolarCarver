// The result card in the bottom right corner of Simulate's view (simulate design, section 3), for the selected study of sun or sky: a table of
// the cases on the study's surfaces (the empty site, the maximum volume, what the study has on the site), with the mean, the lowest tenth
// (10th percentile), the reduction against the empty site and, with a target, the share of points at or above it. The faces of the study's
// building have a table of their own ("The massing"), with the reduction by its own shade, and one by orientation in a fold, closed at first,
// so the card stays small over the view. A table without points is left out, and a result without test points shows no card.
import { messages } from "../messages";
import { formattedNumber } from "../format_numbers";
import { FACING_GROUPS, type StudyStatistics } from "../viewer/study_values";
import { FiguresTable, type FiguresRow } from "./FiguresTable";
import { ResultCardFrame } from "./ResultCardFrame";
import type { StudyCard } from "./study_card";
import { viewPercent } from "./view_study_words";

const hasPoints = (statistics: StudyStatistics | null): statistics is StudyStatistics => statistics !== null && !Number.isNaN(statistics.mean);

const rowOf = (name: string, { mean, lowestTenth, shareAtTarget, keptShare }: StudyStatistics): FiguresRow =>
  ({ name, mean, lowestTenth, shareAtTarget, lost: keptShare === null ? null : Math.max(0, 1 - keptShare) });

export function ResultCard({ card }: { card: StudyCard }) {
  const { unit, rows, groundLeftOut, sunDayStep } = card;
  const own = card.building !== null && hasPoints(card.building.statistics) ? card.building : null;
  if (rows.length === 0 && own === null) return null;           // a result without test points has nothing to say
  const orientations = own === null ? [] : FACING_GROUPS.flatMap((group) => {
    const statistics = own.byFacing[group];
    return hasPoints(statistics) ? [rowOf(messages.resultFacings[group], statistics)] : [];
  });
  const ofPercent = unit === messages.units.percent;
  const format = ofPercent ? viewPercent : formattedNumber;
  const selfShading = { title: messages.resultSelfShading, help: messages.resultSelfShadingHelp };
  return (
    <ResultCardFrame>
      {sunDayStep > 1 && <p className="result-card-note">{messages.resultQuick(sunDayStep)}</p>}
      {!ofPercent && <p className="result-card-note">{messages.resultUnit(unit)}</p>}
      {rows.length > 0 && (
        <div className="result-card-block">
          {own !== null && <h3>{messages.resultSurroundings}</h3>}
          <FiguresTable title={messages.studyAccountFor} label={messages.resultSurroundings} format={format}
                        decrease={{ title: messages.viewColumns.lost, help: messages.viewLostNote.building }}
                        rows={rows.map((row) => ({ ...row, name: messages.studyStands[row.case] }))} />
          {groundLeftOut && <p className="result-card-note">{messages.resultGroundLeftOut}</p>}
        </div>
      )}
      {own !== null && (
        <div className="result-card-block result-card-building">
          <h3>{messages.resultBuilding[own.stand]}</h3>
          <FiguresTable title={messages.resultFacingColumn} label={messages.resultBuilding[own.stand]} format={format} decrease={selfShading}
                        rows={[rowOf(messages.resultAllFaces, own.statistics)]} />
          {orientations.length > 1 && (
            <details className="result-card-facings-fold">
              <summary>{messages.resultByFacing}</summary>
              <FiguresTable title={messages.resultFacingColumn} label={messages.resultByFacing} format={format} decrease={selfShading} rows={orientations} />
            </details>
          )}
        </div>
      )}
    </ResultCardFrame>
  );
}
