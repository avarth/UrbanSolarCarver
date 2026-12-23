import { expect, test } from "vitest";
import { renderForTest } from "../viewer_overlays/render_for_test";
import { ReportMarkdown, reportBlocks } from "./report_markdown";

const REPORT = [
  "# UrbanSolarCarver run report", "", "*Generated 2026-12-17 15:10:09*", "", "## Configuration", "",
  "| Parameter | Value |", "|-----------|-------|", "| Mode | Solar energy (`irradiance`) |", "| Voxel size | 1.0 m |", "",
  "## Thresholding", "", "- **Carving rule:** Performance to keep (`performance_kept`)", "- **Volume kept:** 66.2%", "",
  "### Context and terrain", "", "Each criterion decides among", "the voxels the one before it kept.",
].join("\r\n");

test("the report's markdown becomes headings, a table, a list and a paragraph of joined lines", () => {
  expect(reportBlocks(REPORT)).toEqual([
    { kind: "heading", level: 1, text: "UrbanSolarCarver run report" },
    { kind: "paragraph", text: "*Generated 2026-12-17 15:10:09*" },
    { kind: "heading", level: 2, text: "Configuration" },
    { kind: "table", header: ["Parameter", "Value"], rows: [["Mode", "Solar energy (`irradiance`)"], ["Voxel size", "1.0 m"]] },
    { kind: "heading", level: 2, text: "Thresholding" },
    { kind: "list", items: ["**Carving rule:** Performance to keep (`performance_kept`)", "**Volume kept:** 66.2%"] },
    { kind: "heading", level: 3, text: "Context and terrain" },
    { kind: "paragraph", text: "Each criterion decides among the voxels the one before it kept." },
  ]);
});

test("the report is drawn with its marks as elements, and no markdown signs or HTML from it are left in the text", () => {
  const rendered = renderForTest(<ReportMarkdown markdown={REPORT + "\r\n\r\n- a <b>tag</b> stays text"} />);
  const body = rendered.container.querySelector(".run-report-body")!;
  expect([...body.querySelectorAll("h3, h4, h5")].map((heading) => heading.tagName + " " + heading.textContent))
    .toEqual(["H3 UrbanSolarCarver run report", "H4 Configuration", "H4 Thresholding", "H5 Context and terrain"]);
  expect(body.querySelector("em")!.textContent).toBe("Generated 2026-12-17 15:10:09");
  expect([...body.querySelectorAll("tbody td")].map((cell) => cell.textContent)).toEqual(["Mode", "Solar energy (irradiance)", "Voxel size", "1.0 m"]);
  expect(body.querySelector("li strong")!.textContent).toBe("Carving rule:");
  expect(body.querySelector("td code")!.textContent).toBe("irradiance");
  expect(body.textContent).not.toMatch(/\*\*|`|\|---/);
  expect(body.querySelector("b")).toBeNull();
  expect(body.textContent).toContain("a <b>tag</b> stays text");
  rendered.unmount();
});

test("the project report's marks: a numbered list, an escaped bar in a cell and escaped signs read as themselves", () => {
  const markdown = "1. **a\\*b**: one\n2. two\nafter\n\n| A | B |\n| --- | --- |\n| x\\|y | z |";
  expect(reportBlocks(markdown)).toEqual([
    { kind: "list", ordered: true, items: ["**a\\*b**: one", "two"] },
    { kind: "paragraph", text: "after" },
    { kind: "table", header: ["A", "B"], rows: [["x\\|y", "z"]] },
  ]);
  const rendered = renderForTest(<ReportMarkdown markdown={markdown} />);
  const body = rendered.container.querySelector(".run-report-body")!;
  expect([...body.querySelectorAll("ol > li")].map((item) => item.textContent)).toEqual(["a*b: one", "two"]);
  expect(body.querySelector("ol strong")!.textContent).toBe("a*b");
  expect([...body.querySelectorAll("tbody td")].map((cell) => cell.textContent)).toEqual(["x|y", "z"]);
  rendered.unmount();
});
