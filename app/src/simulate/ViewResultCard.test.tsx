import { afterEach, expect, test } from "vitest";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { ViewStudyCard } from "./view_study_card";
import { ViewResultCard } from "./ViewResultCard";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const CARD: ViewStudyCard = {
  from: "surfaces", unit: "%", byFacing: [], features: [], facesAwayShare: 0, belowHorizonOpen: false, groundLeftOut: false, onNeighbors: false,
  parts: [{ surface: "facade", rows: [
    { case: "without_context", mean: 50, lowestTenth: 50, lost: null, shareAtTarget: null },
    { case: "none", mean: 31, lowestTenth: 12, lost: 0.38, shareAtTarget: null },
    { case: "max_volume", mean: 17, lowestTenth: 4, lost: 0.45, shareAtTarget: null },
    { case: "envelope", mean: 26.04, lowestTenth: 9, lost: 0.16, shareAtTarget: null },
  ] }],
};
const show = (card: ViewStudyCard) => { rendered = renderForTest(<ViewResultCard card={card} />); };
const text = (text: string | null) => (text ?? "").replace(/\u00a0/g, " ");
const table = (index = 0) => [...rendered!.container.querySelectorAll("table")[index].querySelectorAll("tr")]
  .map((row) => [...row.children].map((cell) => text(cell.textContent)));
const notes = () => [...rendered!.container.querySelectorAll(".result-card-note")].map((note) => text(note.textContent));
const headings = () => [...rendered!.container.querySelectorAll("h3")].map((heading) => heading.textContent);

test("the cases of a facade study stand in one table, with what each loses", () => {
  show(CARD);
  expect(headings()).toEqual([]);
  expect(table()).toEqual([
    ["Built on the site", "Mean", "Lowest 10 %", "Lost"],
    ["Without neighbors", "50 %", "50 %", ""],
    ["Empty site", "31 %", "12 %", "38 %"],
    ["Maximum volume", "17 %", "4 %", "45 %"],
    ["Envelope", "26 %", "9 %", "16 %"],
  ]);
  expect(notes()).toEqual(["Lost compares the empty site with the site without neighbors, and the other cases with the empty site."]);
});

test("without neighbors to compare with, the note names the empty site alone", () => {
  show({ ...CARD, parts: [{ surface: "facade", rows: CARD.parts[0].rows.slice(1).map((row, index) => (index === 0 ? { ...row, lost: null } : row)) }] });
  expect(notes()).toEqual(["Lost compares each case with the empty site."]);
});

test("surfaces facing up and facades have a table each, with the share at the target when there is one", () => {
  const rows = [{ case: "none" as const, mean: 90, lowestTenth: 80, lost: null, shareAtTarget: 0.755 }];
  show({ ...CARD, parts: [{ surface: "up", rows }, { surface: "facade", rows }], belowHorizonOpen: true, groundLeftOut: true, facesAwayShare: 0.38 });
  expect(headings()).toEqual(["Surfaces facing up", "Facades"]);
  expect(table()).toEqual([["Built on the site", "Mean", "Lowest 10 %", "At target"], ["Empty site", "90 %", "80 %", "76 %"]]);
  expect(notes()).toEqual([
    "38 % of the surface faces away from the features.",
    "No terrain in the project: directions below the horizon count as open.",
    "Ground under buildings is left out.",
  ]);
});

test("a study of the building has its roofs and facades apart, and the facades by compass point open at first", () => {
  show({ ...CARD, from: "building", parts: [
    { surface: "up", rows: [{ case: "envelope", mean: 90, lowestTenth: 80, lost: null, shareAtTarget: null }] },
    { surface: "facade", rows: [{ case: "envelope", mean: 40, lowestTenth: 20, lost: null, shareAtTarget: null }] },
  ], byFacing: [{ facing: "S", mean: 45, lowestTenth: 25, shareAtTarget: null }] });
  expect(table(0)).toEqual([["Envelope", "Mean", "Lowest 10 %"], ["Roofs", "90 %", "80 %"], ["Facades", "40 %", "20 %"]]);
  expect(table(1)).toEqual([["Facing", "Mean", "Lowest 10 %"], ["South", "45 %", "25 %"]]);
  expect(rendered!.container.querySelector("details")!.open).toBe(true);
  expect(rendered!.container.textContent).not.toContain("empty site");
});

test("two or more features have their means in a table, by surface", () => {
  show({ ...CARD, features: [{ name: "Sea", up: null, facade: { open: 60, envelope: 30 } }, { name: "Hill", up: null, facade: null }] });
  expect(table(1)).toEqual([["Feature", "Empty site", "Envelope"], ["Sea", "60 %", "30 %"], ["Hill", "", ""]]);
});

test("a study whose every point faces away says so, with no table and no NaN", () => {
  show({ ...CARD, parts: [], facesAwayShare: 1 });
  expect(rendered!.container.querySelector("table")).toBeNull();
  expect(notes()).toEqual(["100 % of the surface faces away from the features."]);
  expect(rendered!.container.textContent).not.toContain("NaN");
});

test("a result without test points shows no card", () => {
  show({ ...CARD, parts: [] });
  expect(rendered!.container.querySelector(".result-card")).toBeNull();
});
