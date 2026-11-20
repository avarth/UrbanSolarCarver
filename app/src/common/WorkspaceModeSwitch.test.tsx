import { expect, test } from "vitest";
import { renderForTest } from "../viewer_overlays/render_for_test";
import { WorkspaceModeSwitch } from "./WorkspaceModeSwitch";

test("the workspaces read Carve, Develop, Simulate, Inspect, the one in use pressed", () => {
  const rendered = renderForTest(<WorkspaceModeSwitch mode="develop" onChange={() => {}} />);
  const buttons = [...rendered.container.querySelectorAll("button")];
  expect(buttons.map((button) => button.textContent)).toEqual(["Carve", "Develop", "Simulate", "Inspect"]);
  expect(buttons.filter((button) => button.getAttribute("aria-pressed") === "true").map((button) => button.textContent)).toEqual(["Develop"]);
  rendered.unmount();
});
