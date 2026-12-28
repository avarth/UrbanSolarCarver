// The result card of a view study (design/view-study.md), in the place of the other studies' card: a table of the empty site, the maximum
// volume and what the study has on the site, with the mean, the reduction against the empty site and, with a target, the share of points
// at or above it; how that loss is spread; for the new building its faces by the way they face; and, for two or more distant features, a
// table of their means. The viewpoint is chosen in the study's settings. The rules of the calculation, what it leaves out and the case
// without neighbors are in the project report and the documentation (user, 2026-12-27); a warning is left here only for figures that
// are missing or too high.
import { messages } from "../messages";
import { FiguresTable } from "./FiguresTable";
import { LossSpread } from "./LossSpread";
import { ResultCardFrame } from "./ResultCardFrame";
import { WITHOUT_CONTEXT, type ViewStudyCard } from "./view_study_card";
import { viewCaseName, viewFeatureCasesOf, viewPercent, viewResultWarningsOf } from "./view_study_words";

function FeatureTable({ card }: { card: ViewStudyCard }) {
  const cases = viewFeatureCasesOf(card).filter((each) => each.case !== WITHOUT_CONTEXT);
  return (
    <details className="result-card-facings-fold">
      <summary>{messages.viewByFeature}</summary>
      <table className="result-card-facings" aria-label={messages.viewByFeature}>
        <thead>
          <tr>
            <th scope="col">{messages.viewFeatureColumn}</th>
            {cases.map((each) => <th key={each.case} scope="col">{viewCaseName(each.case)}</th>)}
          </tr>
        </thead>
        <tbody>
          {card.features.map((feature, index) => (
            <tr key={index}>
              <th scope="row">{feature.name}</th>
              {cases.map(({ case: each, column }) => {
                const mean = feature.means?.[column];
                return <td key={each}>{mean == null ? "" : viewPercent(mean)}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

interface ViewResultCardProps {
  card: ViewStudyCard;
  /** The view is coloured by the share each point keeps, and the switch to and from it. */
  whereShown: boolean;
  onShowWhere: (shown: boolean) => void;
}

export function ViewResultCard({ card, whereShown, onShowWhere }: ViewResultCardProps) {
  const warnings = viewResultWarningsOf(card);
  if (card.rows.length === 0 && warnings.length === 0) return null;           // a result without test points has nothing to say
  const ofBuilding = card.from === "building";
  const rows = card.rows.filter((row) => row.case !== WITHOUT_CONTEXT);
  // The empty site is compared with the site without neighbors, which is not among the rows here
  const tableRows = rows.map((row) => ({ ...row, name: viewCaseName(row.case), lost: row.case === "none" ? null : row.lost }));
  // What the study has on the site is the last row
  const last = rows.at(-1), loss = ofBuilding || last === undefined || last.case === "none" ? null : last.loss;
  return (
    <ResultCardFrame className="view-result-card">
      {warnings.map((warning) => <p key={warning} className="view-warning">{warning}</p>)}
      {rows.length > 0 && ofBuilding && <h3>{messages.resultBuilding[rows[0].case]}</h3>}
      {rows.length > 0 && (ofBuilding ? (
        <FiguresTable title={messages.resultFacingColumn} label={viewCaseName(rows[0].case)} format={viewPercent}
                      rows={[{ ...tableRows[0], name: messages.resultAllFaces }, ...card.byFacing.map(({ facing, ...figures }) => ({ ...figures, name: messages.resultFacings[facing] }))]} />
      ) : (
        <FiguresTable title={messages.studyAccountFor} label={messages.viewpoints[card.viewpoint]} format={viewPercent} rows={tableRows} />
      ))}
      {loss !== null && <LossSpread spread={loss} stand={viewCaseName(last!.case)} whereShown={whereShown} onShowWhere={onShowWhere} />}
      {card.features.length > 1 && rows.length > 0 && <FeatureTable card={card} />}
    </ResultCardFrame>
  );
}
