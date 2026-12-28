import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { LossSpread } from "../viewer/study_values";
import { ResultCard } from "./ResultCard";
import type { StudyCard, StudyFigures } from "./study_card";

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
const SPREAD: LossSpread = { unaffected: 0.72, some: 0.13, large: 0.15, nothingBefore: 0 };
const CARD: StudyCard = {
  unit: "h", sunDayStep: 1, building: null, loss: SPREAD,
  rows: [{ case: "none", mean: 3.64, shareAtTarget: null, lost: null }, { case: "max_volume", mean: 2.84, shareAtTarget: null, lost: 0.219 },
         { case: "envelope", mean: 3.6, shareAtTarget: null, lost: 0.011 }],
};
const show = (card: Partial<StudyCard>, props: Partial<Parameters<typeof ResultCard>[0]> = {}) => {
  rendered = renderForTest(<ResultCard card={{ ...CARD, ...card }} whereShown={false} onShowWhere={() => {}} {...props} />);
};
const keyTexts = () => [...rendered!.container.querySelectorAll(".volume-bar-key-part")].map((part) => text(part.textContent));

test("a table compares the cases on the same points, with the unit in its heading", () => {
  show({ loss: null });
  expect(rendered!.container.querySelector(".result-card")!.getAttribute("aria-label")).toBe("Result");
  expect(headings()).toEqual([]);         // one table needs no heading
  expect(cells(0)).toEqual([["Built on the site", "Mean (h)", "Reduction"], ["Empty site", "3.64", ""], ["Maximum volume", "2.84", "21.9 %"], ["Envelope", "3.6", "1.1 %"]]);
  expect(notes()).toEqual([]);
});

test("a bar shows how the loss is spread, the largest first, and leaves out the parts that would read as none", () => {
  show({});
  expect(headings()).toEqual(["Envelope compared with the empty site"]);
  expect(keyTexts()).toEqual(["15 % loses over 20 %", "13 % loses less", "72 % unaffected"]);
  expect(text(rendered!.container.querySelector(".volume-bar")!.getAttribute("aria-label"))).toBe("Of the surface: 15 % loses over 20 %, 13 % loses less, 72 % unaffected.");
  rendered!.unmount();
  show({ loss: { unaffected: 0, some: 0, large: 0, nothingBefore: 1 } });         // nothing to lose
  expect(rendered!.container.querySelector(".loss-spread")).toBeNull();
});

test("the button under the bar shows where the loss is large, and back; without a large loss there is none", () => {
  const onShowWhere = vi.fn();
  const button = () => rendered!.container.querySelector<HTMLButtonElement>(".loss-spread-where")!;
  show({}, { onShowWhere });
  expect(button().getAttribute("aria-pressed")).toBe("false");
  act(() => button().click());
  expect(onShowWhere).toHaveBeenLastCalledWith(true);
  rendered!.unmount();
  show({}, { onShowWhere, whereShown: true });
  expect(button().getAttribute("aria-pressed")).toBe("true");
  act(() => button().click());
  expect(onShowWhere).toHaveBeenLastCalledWith(false);
  rendered!.unmount();
  show({ loss: { unaffected: 0.4, some: 0.6, large: 0, nothingBefore: 0 } });
  expect(button()).toBeNull();
});

test("percentages carry their unit in the table, and a target adds a column", () => {
  show({ unit: "%", loss: null, rows: [{ case: "none", mean: 81.4, shareAtTarget: 0.755, lost: null }] });
  expect(cells(0)).toEqual([["Built on the site", "Mean", "At target"], ["Empty site", "81 %", "76 %"]]);
});

test("a result without test points shows no card, not a mean of NaN", () => {
  show({ rows: [], building: null });
  expect(rendered!.container.querySelector(".result-card")).toBeNull();
});

test("a quick calculation says so", () => {
  show({ sunDayStep: 3 });
  expect(notes()).toEqual(["Quick calculation from every 3rd day"]);
});

test("the faces of the building have a table of their own, by orientation", () => {
  const facing = (mean: number, shareAtTarget: number): StudyFigures => ({ mean, shareAtTarget });
  show({ unit: "kWh/m²", loss: null, rows: [{ case: "none", mean: 412.4, shareAtTarget: 0.5, lost: null }],
         building: { stand: "massing", figures: facing(300, 0.4), byFacing: { roof: facing(900, 1), N: facing(100, 0), E: null, S: facing(500, 0.75), W: null } } });
  expect(headings()).toEqual(["Study surfaces", "The massing"]);
  // An orientation without points (east, west) is left out
  expect(cells(1)).toEqual([["Orientation", "Mean (kWh/m²)", "At target"], ["All faces", "300", "40 %"], ["Roofs", "900", "100 %"], ["North", "100", "0 %"], ["South", "500", "75 %"]]);
});

test("a study of the building's faces alone shows only their table, under the building's name", () => {
  const faces: StudyFigures = { mean: 4, shareAtTarget: null };
  show({ rows: [], loss: null, building: { stand: "envelope", figures: faces, byFacing: { roof: faces, N: null, E: null, S: null, W: null } } });
  expect(headings()).toEqual(["The envelope"]);
  expect(cells(0)).toEqual([["Orientation", "Mean (h)"], ["All faces", "4"]]);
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
