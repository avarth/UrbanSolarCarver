import { act } from "react";
import { afterEach, expect, test } from "vitest";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { StudyStatistics } from "../viewer/study_values";
import { ResultCard } from "./ResultCard";
import type { StudyCard } from "./study_card";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const text = (value: string | null | undefined) => (value ?? "").replace(/[\u00a0\u202f]/g, " ");
const tables = () => [...rendered!.container.querySelectorAll("table")];
const cells = (index: number) => [...tables()[index].querySelectorAll("tr")].map((row) => [...row.children].map((cell) => text(cell.firstChild?.textContent)));
const headings = () => [...rendered!.container.querySelectorAll(".result-card h3")].map((heading) => heading.textContent);
const notes = () => [...rendered!.container.querySelectorAll(".result-card-note")].map((note) => text(note.textContent));
const NONE: StudyStatistics = { mean: NaN, lowestTenth: NaN, shareAtTarget: null, keptShare: null };
const CARD: StudyCard = {
  unit: "h", sunDayStep: 1, groundLeftOut: false, building: null,
  rows: [{ case: "none", mean: 3.64, lowestTenth: 1.2, shareAtTarget: null, lost: null }, { case: "max_volume", mean: 2.84, lowestTenth: 0.5, shareAtTarget: null, lost: 0.219 },
         { case: "envelope", mean: 3.6, lowestTenth: 0.9, shareAtTarget: null, lost: 0.011 }],
};
const show = (card: Partial<StudyCard>) => { rendered = renderForTest(<ResultCard card={{ ...CARD, ...card }} />); };

test("a table compares the cases on the same points, with the unit said once", () => {
  show({});
  expect(rendered!.container.querySelector(".result-card")!.getAttribute("aria-label")).toBe("Result");
  expect(headings()).toEqual([]);         // one table needs no heading
  expect(cells(0)).toEqual([["Built on the site", "Mean", "Lowest 10 %", "Reduction"], ["Empty site", "3.64", "1.2", ""], ["Maximum volume", "2.84", "0.5", "21.9 %"],
                            ["Envelope", "3.6", "0.9", "1.1 %"]]);
  expect(notes()).toEqual(["Values in h"]);
});

test("the reduction explains itself under its (i)", () => {
  show({});
  act(() => rendered!.container.querySelector<HTMLButtonElement>(".setting-info")!.click());
  expect(rendered!.container.querySelector("[role=tooltip]")!.textContent).toBe("Decrease of the mean compared with the empty site.");
});

test("percentages carry their unit in the table, and a target adds a column", () => {
  show({ unit: "%", rows: [{ case: "none", mean: 81.4, lowestTenth: 60, shareAtTarget: 0.755, lost: null }] });
  expect(cells(0)).toEqual([["Built on the site", "Mean", "Lowest 10 %", "At target"], ["Empty site", "81 %", "60 %", "76 %"]]);
  expect(notes()).toEqual([]);
});

test("a result without test points shows no card, not a mean of NaN", () => {
  show({ rows: [], building: null });
  expect(rendered!.container.querySelector(".result-card")).toBeNull();
});

test("the notes say that ground is excluded and that the calculation was a quick one", () => {
  show({ groundLeftOut: true, sunDayStep: 3 });
  expect(notes()).toEqual(["Quick calculation from every 3rd day", "Values in h", "Ground under buildings is excluded."]);
});

test("the faces of the building have a table of their own, with self-shading, and one by orientation that opens", () => {
  const facing = (mean: number, share: number | null, kept = 0.9): StudyStatistics => ({ mean, lowestTenth: mean / 2, shareAtTarget: share, keptShare: kept });
  show({ unit: "kWh/m²", rows: [{ case: "none", mean: 412.4, lowestTenth: 120, shareAtTarget: 0.5, lost: null }],
         building: { stand: "massing", statistics: { mean: 300, lowestTenth: 80, shareAtTarget: 0.4, keptShare: 0.95 },
                     byFacing: { roof: facing(900, 1, 1), N: facing(100, 0), E: null, S: facing(500, 0.75), W: NONE } } });
  expect(headings()).toEqual(["Study surfaces", "The massing"]);
  expect(cells(1)).toEqual([["Orientation", "Mean", "Lowest 10 %", "Self-shading", "At target"], ["All faces", "300", "80", "5.0 %", "40 %"]]);
  // An orientation without points (east, west) is left out.
  expect(cells(2)).toEqual([["Orientation", "Mean", "Lowest 10 %", "Self-shading", "At target"], ["Roofs", "900", "450", "0.0 %", "100 %"], ["North", "100", "50", "10.0 %", "0 %"],
                            ["South", "500", "250", "10.0 %", "75 %"]]);
  expect(rendered!.container.querySelector("summary")!.textContent).toBe("By orientation");
  expect(rendered!.container.querySelector<HTMLDetailsElement>(".result-card-facings-fold")!.open).toBe(false);
});

test("a study of the building's faces alone shows only their table, under the building's name", () => {
  const faces: StudyStatistics = { mean: 4, lowestTenth: 2, shareAtTarget: null, keptShare: null };
  show({ rows: [], building: { stand: "envelope", statistics: faces, byFacing: { roof: faces, N: null, E: null, S: null, W: null } } });
  expect(headings()).toEqual(["The envelope"]);
  expect(cells(0)).toEqual([["Orientation", "Mean", "Lowest 10 %"], ["All faces", "4", "2"]]);
});

test("the card minimizes to its title bar and shows again", () => {
  show({});
  const toggle = rendered!.container.querySelector<HTMLButtonElement>(".result-card-toggle")!;
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  act(() => toggle.click());
  expect(tables()).toHaveLength(0);
  expect(rendered!.container.querySelector(".result-card-title")!.textContent).toBe("Result");
  expect(toggle.getAttribute("aria-label")).toBe("Show the result");
  act(() => toggle.click());
  expect(tables()).toHaveLength(1);
});
