import { afterEach, expect, test, vi } from "vitest";
import { click } from "../viewer_overlays/render_for_test";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { ViewStudyCard } from "./view_study_card";
import { ViewResultCard } from "./ViewResultCard";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const CARD: ViewStudyCard = {
  from: "surfaces", viewpoint: "surface", unit: "%", byFacing: [], features: [], unsuitableShare: 0, included: false, unsupportedShare: 0, method: null, facesAwayShare: 0, belowHorizonOpen: false, groundLeftOut: false, onNeighbors: false,
  rows: [
    { case: "without_context", mean: 50, lowestTenth: 50, lost: null, shareAtTarget: null },
    { case: "none", mean: 31, lowestTenth: 12, lost: 0.38, shareAtTarget: null },
    { case: "max_volume", mean: 17, lowestTenth: 4, lost: 0.45, shareAtTarget: null },
    { case: "envelope", mean: 26.04, lowestTenth: 9, lost: 0.16, shareAtTarget: null },
  ],
};
const show = (card: ViewStudyCard, props: Partial<Parameters<typeof ViewResultCard>[0]> = {}) => {
  rendered = renderForTest(<ViewResultCard card={card} disabled={false} onViewpoint={() => {}} onInclude={() => {}} {...props} />);
};
const text = (text: string | null) => (text ?? "").replace(/\u00a0/g, " ");
const table = (index = 0) => [...rendered!.container.querySelectorAll("table")[index].querySelectorAll("tr")]
  .map((row) => [...row.children].map((cell) => text(cell.textContent)));
const notes = () => [...rendered!.container.querySelectorAll(".result-card-note:not(.view-card-viewpoint)")].map((note) => text(note.textContent));
const warnings = () => [...rendered!.container.querySelectorAll(".view-warning")].map((warning) => text(warning.textContent));

test("the cases of a facade study stand in one table, with what each loses", () => {
  show(CARD);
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
  show({ ...CARD, rows: CARD.rows.slice(1).map((row, index) => (index === 0 ? { ...row, lost: null } : row)) });
  expect(notes()).toEqual(["Lost compares each case with the empty site."]);
});

test("the share at the target has a column when there is one, and the notes say what is left out", () => {
  show({ ...CARD, rows: [{ case: "none", mean: 90, lowestTenth: 80, lost: null, shareAtTarget: 0.755 }], belowHorizonOpen: true, groundLeftOut: true, facesAwayShare: 0.38 });
  expect(table()).toEqual([["Built on the site", "Mean", "Lowest 10 %", "At target"], ["Empty site", "90 %", "80 %", "76 %"]]);
  expect(notes()).toEqual([
    "38 % of the surface faces away from the features.",
    "No terrain in the project: directions below the horizon count as open.",
    "Ground under buildings is left out.",
  ]);
});

test("a study of the building has its one case and its faces by the way they face, open at first", () => {
  show({ ...CARD, from: "building", rows: [{ case: "envelope", mean: 40, lowestTenth: 20, lost: null, shareAtTarget: null }],
         byFacing: [{ facing: "roof", mean: 90, lowestTenth: 80, shareAtTarget: null }, { facing: "S", mean: 45, lowestTenth: 25, shareAtTarget: null }] });
  expect(table(0)).toEqual([["Built on the site", "Mean", "Lowest 10 %"], ["Envelope", "40 %", "20 %"]]);
  expect(table(1)).toEqual([["Facing", "Mean", "Lowest 10 %"], ["Roofs", "90 %", "80 %"], ["South", "45 %", "25 %"]]);
  expect(rendered!.container.querySelector("details")!.open).toBe(true);
  expect(rendered!.container.textContent).not.toContain("empty site");
});

test("two or more features have their means in a table", () => {
  show({ ...CARD, features: [{ name: "Sea", means: { open: 60, envelope: 30 } }, { name: "Hill", means: null }] });
  expect(table(1)).toEqual([["Feature", "Empty site", "Envelope"], ["Sea", "60 %", "30 %"], ["Hill", "", ""]]);
});

test("a study whose every point faces away says so, with no table and no NaN", () => {
  show({ ...CARD, rows: [], facesAwayShare: 1 });
  expect(rendered!.container.querySelector("table")).toBeNull();
  expect(notes()).toEqual(["100 % of the surface faces away from the features."]);
  expect(rendered!.container.textContent).not.toContain("NaN");
});

test("a result without test points shows no card", () => {
  show({ ...CARD, rows: [] });
  expect(rendered!.container.querySelector(".result-card")).toBeNull();
});

test("the card names its viewpoint and switches it", () => {
  const onViewpoint = vi.fn();
  show({ ...CARD, viewpoint: "standing" }, { onViewpoint });
  const [standing, facade] = [...rendered!.container.querySelectorAll<HTMLButtonElement>(".viewpoint-switch button")];
  expect([standing.textContent, standing.getAttribute("aria-pressed"), facade.textContent, facade.getAttribute("aria-pressed")]).toEqual(["Standing person", "true", "Facade or window", "false"]);
  expect(text(rendered!.container.querySelector(".view-card-viewpoint")!.textContent)).toBe("Standing person, eyes 1.5 m above the surface");
  click(standing);
  expect(onViewpoint).not.toHaveBeenCalled();
  click(facade);
  expect(onViewpoint).toHaveBeenCalledExactlyOnceWith("surface");
});

test("surfaces that do not suit the viewpoint are a warning, can be included, and the warning stays; during a run nothing changes", () => {
  const onInclude = vi.fn();
  show({ ...CARD, viewpoint: "standing", unsuitableShare: 0.35 }, { onInclude });
  expect(warnings()).toEqual(["35 % of this area is steeper than 20°, so it does not suit a standing person. It is left out."]);
  click(rendered!.container.querySelector<HTMLInputElement>(".view-include input")!);
  expect(onInclude).toHaveBeenCalledExactlyOnceWith(true);
  rendered!.unmount();
  show({ ...CARD, viewpoint: "standing", unsuitableShare: 0.35, included: true }, { disabled: true, problem: "A run is in progress." });
  expect(warnings()).toEqual(["35 % of this area is steeper than 20°, so it does not suit a standing person. It is counted anyway.", "A run is in progress."]);
  expect([...rendered!.container.querySelectorAll<HTMLButtonElement | HTMLInputElement>(".viewpoint-switch button, .view-include input")].every((control) => control.disabled)).toBe(true);
});

test("the viewpoint can be switched also when nothing suits it", () => {
  show({ ...CARD, viewpoint: "standing", rows: [], unsuitableShare: 1 });
  expect(rendered!.container.querySelector(".viewpoint-switch")).not.toBeNull();
  expect(rendered!.container.querySelector("table")).toBeNull();
});

test("how it was calculated is a closed section with the rules and the values used", () => {
  show({ ...CARD, method: { downward_within_deg: 25.8, direction_count: 720, feature_cell_height_deg: null, lines_per_cell: null, person_height_m: 1.5, standing_max_slope_deg: 20, sample_spacing_m: 1, origin_offset_m: 0.01, surface_tolerance_m: null, ray_length_m: 3000, roof_reach_m: 0.2,
                            ground_max_slope_deg: 45.6, feature_cell_deg: null } });
  const fold = rendered!.container.querySelector<HTMLDetailsElement>(".view-method")!;
  expect(fold.open).toBe(false);
  expect(fold.querySelector("summary")!.textContent).toBe("How this was calculated");
  expect(fold.querySelectorAll("li").length).toBeGreaterThan(5);
});
