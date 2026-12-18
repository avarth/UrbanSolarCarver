// The result card of a view study (design/view-study.md), in the place of the other studies' card: a table of the cases the study
// compares, one for the surfaces that face up and one for the facades, with the mean, the lowest 10 %, what each case loses and, with a
// target, the share of points at or above it. A study of the new building has one case, so its table has the roofs and the facades as
// rows, and the facades by compass point under it. Two or more distant features have a table of their means. The notes say how Lost is
// compared and what the figures leave out.
import { Fragment } from "react";
import { messages } from "../messages";
import { ResultCardFrame } from "./ResultCardFrame";
import type { ViewCaseRow, ViewStudyCard } from "./view_study_card";
import { viewCaseName, viewComparisonOf, viewFeatureCasesOf, viewNotesOf, viewPercent } from "./view_study_words";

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

function FeatureTables({ card, names }: { card: ViewStudyCard; names: Record<"up" | "facade", string> }) {
  const cases = viewFeatureCasesOf(card);
  const surfaces = card.parts.map(({ surface }) => surface).filter((surface) => card.features.some((feature) => feature[surface] !== null));
  return (
    <details className="result-card-facings-fold">
      <summary>{messages.viewByFeature}</summary>
      {surfaces.map((surface) => (
        <Fragment key={surface}>
          {surfaces.length > 1 && <p className="result-card-note">{names[surface]}</p>}
          <table className="result-card-facings" aria-label={`${messages.viewByFeature}, ${names[surface]}`}>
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
                    const mean = feature[surface]?.[column];
                    return <td key={each}>{mean == null ? "" : viewPercent(mean)}</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </Fragment>
      ))}
    </details>
  );
}

export function ViewResultCard({ card }: { card: ViewStudyCard }) {
  const notes = viewNotesOf(card);
  if (card.parts.length === 0 && notes.length === 0) return null;           // a result without test points has nothing to say
  const comparison = viewComparisonOf(card);
  const ofBuilding = card.from === "building";
  const names = ofBuilding ? messages.viewBuildingSurfaces : messages.viewSurfaces;
  const onSite = card.parts[0]?.rows[0]?.case;
  return (
    <ResultCardFrame className="view-result-card">
      {ofBuilding && onSite !== undefined && (
        <FiguresTable title={viewCaseName(onSite)} label={viewCaseName(onSite)}
                      rows={card.parts.flatMap(({ surface, rows }) => rows.map((row) => ({ ...row, name: names[surface] })))} />
      )}
      {!ofBuilding && card.parts.map(({ surface, rows }) => (
        <div key={surface} className="result-card-block">
          {card.parts.length > 1 && <h3>{names[surface]}</h3>}
          <FiguresTable title={messages.studyAccountFor} label={names[surface]} rows={rows.map((row) => ({ ...row, name: viewCaseName(row.case) }))} />
        </div>
      ))}
      {card.byFacing.length > 0 && (
        <details className="result-card-facings-fold" open>
          <summary>{messages.resultByFacing}</summary>
          <FiguresTable title={messages.resultFacingColumns.facing} label={messages.resultByFacing}
                        rows={card.byFacing.map(({ facing, ...figures }) => ({ ...figures, name: messages.resultFacings[facing] }))} />
        </details>
      )}
      {card.features.length > 1 && card.parts.length > 0 && <FeatureTables card={card} names={names} />}
      {comparison !== null && <p className="result-card-note">{messages.viewLostNote[comparison]}</p>}
      {notes.map((note) => <p key={note} className="result-card-note">{note}</p>)}
    </ResultCardFrame>
  );
}
