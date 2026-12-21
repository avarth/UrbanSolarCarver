import { useReducer } from "react";
import { afterEach, expect, test } from "vitest";
import { serviceModes, serviceSchemaWith } from "../../api_client/service_data_for_test";
import { click, renderForTest, type, type RenderedOverlay } from "../../viewer_overlays/render_for_test";
import { formReducer, initialFormState, shownValue, type FormState } from "../form_state";
import { settingsForStep } from "../presentation";
import { SettingField } from "../SettingField";

const SCHEMA = serviceSchemaWith("mode", "tilted_plane_angle_deg");
const MODES = serviceModes("tilted_plane");

let rendered: RenderedOverlay | null = null;
let latest: FormState | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const angleView = () => settingsForStep("settings", "tilted_plane").flatMap((group) => group.essential).find((view) => view.name === "tilted_plane_angle_deg")!;

function Angles({ start }: { start: FormState }) {
  const [state, dispatch] = useReducer(formReducer, start);
  latest = state;
  return <SettingField view={angleView()} form={state} disabled={false} onChange={(values) => dispatch({ type: "values_changed", values })} />;
}

function renderAngles(angle: number | number[]) {
  rendered = renderForTest(<Angles start={initialFormState({ schema: SCHEMA, modes: MODES, settings: { mode: "tilted_plane", tilted_plane_angle_deg: angle }, gridPlan: null })} />);
  return rendered.container;
}

const storedAngle = () => shownValue(latest!, "tilted_plane_angle_deg");
const radio = (container: HTMLElement, value: string) => container.querySelector<HTMLInputElement>(`input[type="radio"][value="${value}"]`)!;

test("the plane is given as an angle at first, and as height to width on request, showing the ratio of the stored angle", () => {
  const container = renderAngles(45);
  expect(radio(container, "angle").checked).toBe(true);
  expect(radio(container, "ratio").parentElement!.textContent).toBe("As height to width");
  click(radio(container, "ratio"));
  expect(container.querySelector<HTMLInputElement>("input.setting-number")!.value).toBe("1");
  expect(container.textContent).toContain(": 1");
  expect(storedAngle()).toBe(45);       // choosing how to type it changes nothing
});

test("a ratio typed is stored as its angle, and shown beside the field", () => {
  const container = renderAngles(45);
  click(radio(container, "ratio"));
  type(container.querySelector<HTMLInputElement>("input.setting-number")!, "1.5");
  expect(storedAngle()).toBe(56.31);
  expect(container.textContent).toContain("= 56.31");
});

test("a negative ratio is refused and the angle stays", () => {
  const container = renderAngles(45);
  click(radio(container, "ratio"));
  type(container.querySelector<HTMLInputElement>("input.setting-number")!, "-1");
  expect(storedAngle()).toBe(45);
});

test("with one value per direction each ratio sets the angle of its own direction", () => {
  const container = renderAngles([45, 45, 45, 45, 45, 45, 45, 45]);
  click(radio(container, "ratio"));
  type(container.querySelector<HTMLInputElement>('input[aria-label="Height to width for test surfaces facing E"]')!, "2");
  expect(storedAngle()).toEqual([45, 45, 63.43, 45, 45, 45, 45, 45]);
});
