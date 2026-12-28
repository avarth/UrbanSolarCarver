import { messages } from "../messages";
import { afterEach, expect, test } from "vitest";
import type { LossSpread } from "../viewer/study_values";
import { VIEW_METHOD } from "../viewer/study_values_for_test";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { ViewStudyCard } from "./view_study_card";
import { ViewResultCard } from "./ViewResultCard";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const SPREAD: LossSpread = { unaffected: 0.5, some: 0.2, large: 0.2, nothingBefore: 0.1 };
const CARD: ViewStudyCard = {
  from: "surfaces", viewpoint: "surface", unit: "%", byFacing: [], features: [], unsuitableShare: 0, included: false, unsupportedShare: 0, method: VIEW_METHOD, facesAwayShare: 0, belowHorizonOpen: false, onNeighbors: false,
  rows: [
    { case: "without_context", mean: 50, lost: null, loss: null, shareAtTarget: null },
    { case: "none", mean: 31, lost: 0.38, loss: { ...SPREAD, large: 0.9 }, shareAtTarget: null },
    { case: "max_volume", mean: 17, lost: 0.45, loss: { ...SPREAD, large: 0.8 }, shareAtTarget: null },
    { case: "envelope", mean: 26.04, lost: 0.16, loss: SPREAD, shareAtTarget: null },
  ],
};
const show = (card: ViewStudyCard) => { rendered = renderForTest(<ViewResultCard card={card} whereShown={false} onShowWhere={() => {}} />); };
const text = (text: string | null) => (text ?? "").replace(/\u00a0/g, " ");
const table = (index = 0) => [...rendered!.container.querySelectorAll("table")[index].querySelectorAll("tr")]
  .map((row) => [...row.children].map((cell) => text(cell.textContent)));
const warnings = () => [...rendered!.container.querySelectorAll(".view-warning")].map((warning) => text(warning.textContent));

test("the cases of a facade study stand in one table, compared with the empty site, with the spread of the loss to what the study stands", () => {
  show(CARD);
  expect(table()).toEqual([["Built on the site", "Mean", "Reduction"], ["Empty site", "31 %", ""], ["Maximum volume", "17 %", "45.0 %"], ["Envelope", "26 %", "16.0 %"]]);
  expect([...rendered!.container.querySelectorAll(".volume-bar-key-part")].map((part) => text(part.textContent)))
    .toEqual(["20 % loses over 20 %", "20 % loses less", "50 % unaffected", "10 % already at 0"]);
  expect(warnings()).toEqual([]);
});

test("a study of the maximum volume has the spread of its own loss, and one of the empty site none", () => {
  show({ ...CARD, rows: CARD.rows.slice(0, 3) });
  expect(text(rendered!.container.querySelector(".volume-bar-key-part")!.textContent)).toBe("80 % loses over 20 %");
  rendered!.unmount();
  show({ ...CARD, rows: CARD.rows.slice(0, 2) });
  expect(table()).toEqual([["Built on the site", "Mean"], ["Empty site", "31 %"]]);
  expect(rendered!.container.querySelector(".loss-spread")).toBeNull();
});

test("the share at the target has a column when there is one; what is left out is said in the report, not here", () => {
  show({ ...CARD, rows: [{ case: "none", mean: 90, lost: null, loss: null, shareAtTarget: 0.755 }], belowHorizonOpen: true, facesAwayShare: 0.38, unsuitableShare: 0.35 });
  expect(table()).toEqual([["Built on the site", "Mean", "At target"], ["Empty site", "90 %", "76 %"]]);
  expect(warnings()).toEqual([]);
});

test("a study of the building has one table of its faces, by the way they face", () => {
  show({ ...CARD, from: "building", rows: [{ case: "envelope", mean: 40, lost: null, loss: null, shareAtTarget: null }],
         byFacing: [{ facing: "roof", mean: 90, shareAtTarget: null }, { facing: "S", mean: 45, shareAtTarget: null }] });
  expect(table()).toEqual([["Orientation", "Mean"], ["All faces", "40 %"], ["Roofs", "90 %"], ["South", "45 %"]]);
  expect(rendered!.container.querySelectorAll("table")).toHaveLength(1);
  expect(rendered!.container.querySelector("table")!.getAttribute("aria-label")).toBe("Envelope");
  expect(rendered!.container.textContent).not.toContain("empty site");
});

test("two or more features have their means in a table that opens, without the case without neighbors", () => {
  show({ ...CARD, features: [{ name: "Sea", means: { without_context: 70, open: 60, envelope: 30 } }, { name: "Hill", means: null }] });
  expect(rendered!.container.querySelector("details")!.open).toBe(false);
  expect(table(1)).toEqual([["Feature", "Empty site", "Envelope"], ["Sea", "60 %", "30 %"], ["Hill", "", ""]]);
});

test("a study without a figure says why, with no table and no NaN", () => {
  show({ ...CARD, rows: [], facesAwayShare: 1 });
  expect(rendered!.container.querySelector("table")).toBeNull();
  expect(warnings()).toEqual(["100 % of the surface faces away from the features."]);
  expect(rendered!.container.textContent).not.toContain("NaN");
  rendered!.unmount();
  show({ ...CARD, viewpoint: "standing", rows: [], unsuitableShare: 1 });
  expect(warnings()[0]).toContain("There is no result, because every surface is steeper than 20°");
});

test("figures that are too high are a warning", () => {
  show({ ...CARD, viewpoint: "standing", unsupportedShare: 0.5 });
  expect(warnings()).toEqual([text(messages.viewUnsupportedSlope("50 %"))]);
});

test("a result without test points shows no card", () => {
  show({ ...CARD, rows: [] });
  expect(rendered!.container.querySelector(".result-card")).toBeNull();
});
