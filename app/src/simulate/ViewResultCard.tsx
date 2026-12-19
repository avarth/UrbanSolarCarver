// The result card of a view study (design/view-study.md), in the place of the other studies' card: the viewpoint, switched here without a
// run, with a warning about the surfaces that do not suit it; a table of the cases the study compares, with the mean, the lowest 10 %,
// what each case loses and, with a target, the share of points at or above it; for the new building its faces by the way they face. Two
// or more distant features have a table of their means. The notes say how Lost is compared and what the figures leave out, and How this was
// calculated lists the rules and tolerances.
import { messages } from "../messages";
import { ResultCardFrame } from "./ResultCardFrame";
import type { Viewpoint } from "../viewer/viewpoint";
import { IncludeUnsuitable, ViewpointSwitch } from "./ViewpointSwitch";
import type { ViewCaseRow, ViewStudyCard } from "./view_study_card";
import { viewCaseName, viewComparisonOf, viewFeatureCasesOf, viewMethodOf, viewNotesOf, viewpointLineOf, viewPercent, viewWarningsOf } from "./view_study_words";

type Figures = Pick<ViewCaseRow, "mean" | "lowestTenth" | "shareAtTarget"> & { lost?: number | null };

function FiguresTable({ title, label, rows }: { title: string; label: string; rows: ({ name: string } & Figures)[] }) {
  const withLost = rows.some((row) => row.lost != null);
  const withTarget = rows.some((row) => row.shareAtTarget !== null);
  return (
    <table className="result-card-facings" aria-label={label}>
      <thead>
        <tr>
          <th scope="col">{title}</th>
          <th scope="col">{messages.viewColumns.mean}</th>
          <th scope="col">{messages.viewColumns.lowestTenth}</th>
          {withLost && <th scope="col">{messages.viewColumns.lost}</th>}
          {withTarget && <th scope="col">{messages.viewColumns.atTarget}</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.name}>
            <th scope="row">{row.name}</th>
            <td>{viewPercent(row.mean)}</td>
            <td>{viewPercent(row.lowestTenth)}</td>
            {withLost && <td>{row.lost == null ? "" : viewPercent(row.lost * 100)}</td>}
            {withTarget && <td>{row.shareAtTarget === null ? "" : viewPercent(row.shareAtTarget * 100)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function FeatureTable({ card }: { card: ViewStudyCard }) {
  const cases = viewFeatureCasesOf(card);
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
  /** The study cannot be changed now (a run of the project), so the viewpoint stays. */
  disabled: boolean;
  onViewpoint: (viewpoint: Viewpoint) => void;
  onInclude: (include: boolean) => void;
  /** Why the last change of the viewpoint was refused; absent: none. */
  problem?: string | null;
}

export function ViewResultCard({ card, disabled, onViewpoint, onInclude, problem = null }: ViewResultCardProps) {
  const notes = viewNotesOf(card), warnings = viewWarningsOf(card), method = viewMethodOf(card);
  if (card.rows.length === 0 && notes.length === 0 && warnings.length === 0) return null;           // a result without test points has nothing to say
  const comparison = viewComparisonOf(card);
  return (
    <ResultCardFrame className="view-result-card">
      <ViewpointSwitch viewpoint={card.viewpoint} disabled={disabled} onChange={onViewpoint} />
      <p className="result-card-note view-card-viewpoint">{viewpointLineOf(card)}</p>
      {warnings.map((warning) => <p key={warning} className="view-warning">{warning}</p>)}
      {card.unsuitableShare > 0 && <IncludeUnsuitable included={card.included} disabled={disabled} onChange={onInclude} />}
      {problem !== null && <p className="view-warning" role="alert">{problem}</p>}
      {card.rows.length > 0 && (
        <FiguresTable title={messages.studyAccountFor} label={messages.viewpoints[card.viewpoint]} rows={card.rows.map((row) => ({ ...row, name: viewCaseName(row.case) }))} />
      )}
      {card.byFacing.length > 0 && (
        <details className="result-card-facings-fold" open>
          <summary>{messages.resultByFacing}</summary>
          <FiguresTable title={messages.resultFacingColumns.facing} label={messages.resultByFacing}
                        rows={card.byFacing.map(({ facing, ...figures }) => ({ ...figures, name: messages.resultFacings[facing] }))} />
        </details>
      )}
      {card.features.length > 1 && card.rows.length > 0 && <FeatureTable card={card} />}
      {comparison !== null && <p className="result-card-note">{messages.viewLostNote[comparison]}</p>}
      {notes.map((note) => <p key={note} className="result-card-note">{note}</p>)}
      {method.length > 0 && (
        <details className="result-card-facings-fold view-method">
          <summary>{messages.viewMethodTitle}</summary>
          <dl>{method.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
        </details>
      )}
    </ResultCardFrame>
  );
}
