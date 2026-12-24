import { afterEach, expect, test } from "vitest";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ResultBlock, ResultRow, VolumeRow } from "./ResultBlock";
import type { VolumeFigures } from "./volume_figures";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

// The Daylight criterion of the example "Tower beside a park", third in its chain.
const TOWER_DAYLIGHT: VolumeFigures = {
  volume: 0.28, volumeOfReceived: 0.7658,
  parts: { kept: 0.28, removedByRule: 0, removedBySlopeLimit: 0.0856, removedByEarlierCriteria: 0.6344 },
};

function show(figures: VolumeFigures) {
  rendered = renderForTest(<ResultBlock><VolumeRow figures={figures} /></ResultBlock>);
  return rendered.container;
}
const noteTexts = (container: HTMLElement) => [...container.querySelectorAll(".result-row-note")].map((note) => note.textContent);
const barParts = (container: HTMLElement) => [...container.querySelectorAll<HTMLElement>(".volume-bar .volume-bar-part")];
const partNames = (container: HTMLElement) => barParts(container).map((part) => part.className.replace("volume-bar-part volume-bar-part-", ""));
const keyTexts = (container: HTMLElement) => [...container.querySelectorAll(".volume-bar-key-part")].map((part) => part.textContent);

test("the block has its heading, and a row its name, its figure and its notes in order", () => {
  rendered = renderForTest((
    <ResultBlock>
      <ResultRow name="Performance" figure={"78.9\u00a0%"} notes={["Required 70\u00a0%, already reached", "73.4\u00a0% before carving"]} />
    </ResultBlock>
  ));
  const { container } = rendered;
  expect(container.querySelector("h3")!.textContent).toBe("With current settings");
  const row = container.querySelector(".result-row")!;
  expect(row.querySelector(".result-row-name")!.textContent).toBe("Performance");
  expect(row.querySelector(".result-row-figure")!.textContent).toBe("78.9\u00a0%");
  expect(noteTexts(container)).toEqual(["Required 70\u00a0%, already reached", "73.4\u00a0% before carving"]);
});

test("the volume row of a criterion that received less than the maximum volume names both shares", () => {
  const container = show(TOWER_DAYLIGHT);
  expect(container.querySelector(".result-row-name")!.textContent).toBe("Volume");
  expect(container.querySelector(".result-row-figure")!.textContent).toBe("28.0\u00a0%");
  expect(noteTexts(container)).toEqual(["of the maximum volume; 76.6\u00a0% of what the earlier criteria left"]);
});

test("the volume row of a criterion that received the whole maximum volume names it alone", () => {
  const first: VolumeFigures = { volume: 0.6988, volumeOfReceived: 0.6988, parts: { kept: 0.6988, removedByRule: 0.3012, removedBySlopeLimit: 0, removedByEarlierCriteria: 0 } };
  expect(noteTexts(show(first))).toEqual(["of the maximum volume"]);
  rendered!.unmount();
  // Also a later criterion, when the ones before it removed nothing that reads above 0.0 %
  const afterNothingRemoved: VolumeFigures = { volume: 0.5, volumeOfReceived: 0.5002, parts: { kept: 0.5, removedByRule: 0.4996, removedBySlopeLimit: 0, removedByEarlierCriteria: 0.0004 } };
  expect(noteTexts(show(afterNothingRemoved))).toEqual(["of the maximum volume"]);
});

test("the bar has a part for each share that is not 0.0 %, as wide as its share, and its label says them", () => {
  const container = show(TOWER_DAYLIGHT);
  expect(partNames(container)).toEqual(["kept", "slope", "earlier"]);
  expect(barParts(container).map((part) => part.style.flexGrow)).toEqual(["0.28", "0.0856", "0.6344"]);
  const bar = container.querySelector(".volume-bar")!;
  expect(bar.getAttribute("role")).toBe("img");
  expect(bar.getAttribute("aria-label")).toBe("Of the maximum volume: kept 28.0\u00a0%, slope limit 8.6\u00a0%, earlier criteria 63.4\u00a0%.");
  expect(keyTexts(container)).toEqual(["kept 28.0\u00a0%", "slope limit 8.6\u00a0%", "earlier criteria 63.4\u00a0%"]);
});

test("what the criterion's rule removed has a part of its own", () => {
  const views: VolumeFigures = { volume: 0.3657, volumeOfReceived: 0.5233, parts: { kept: 0.3657, removedByRule: 0.3331, removedBySlopeLimit: 0, removedByEarlierCriteria: 0.3012 } };
  const container = show(views);
  expect(partNames(container)).toEqual(["kept", "rule", "earlier"]);
  expect(keyTexts(container)).toEqual(["kept 36.6\u00a0%", "removed 33.3\u00a0%", "earlier criteria 30.1\u00a0%"]);
});

test("a share that reads 0.0 % has no part and is not named", () => {
  const sliver: VolumeFigures = { volume: 0.9996, volumeOfReceived: 0.9996, parts: { kept: 0.9996, removedByRule: 0.0004, removedBySlopeLimit: 0, removedByEarlierCriteria: 0 } };
  const container = show(sliver);
  expect(partNames(container)).toEqual(["kept"]);
  expect(keyTexts(container)).toEqual(["kept 100.0\u00a0%"]);
});

test("a criterion that kept nothing has no kept part", () => {
  const nothing: VolumeFigures = { volume: 0, volumeOfReceived: 0, parts: { kept: 0, removedByRule: 0.4, removedBySlopeLimit: 0, removedByEarlierCriteria: 0.6 } };
  const container = show(nothing);
  expect(container.querySelector(".result-row-figure")!.textContent).toBe("0.0\u00a0%");
  expect(partNames(container)).toEqual(["rule", "earlier"]);
  expect(barParts(container).map((part) => part.style.flexGrow)).toEqual(["0.4", "0.6"]);
});
