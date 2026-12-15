import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { inProjectSession } from "../api_client/project_session_for_test";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { useTypicalBuilding, type TypicalBuildingHook, type TypicalBuildingValues } from "./use_typical_building";

let rendered: RenderedOverlay | null = null;
let latest: TypicalBuildingHook | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  latest = null;
  vi.unstubAllGlobals();
});

const VALUES: TypicalBuildingValues = { floor_area_m2: 100 };
const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });

function Probe({ onSaved }: { onSaved: () => void }) {
  latest = useTypicalBuilding({ active: false, runActive: false, weatherRevision: 0, onSaved });
  return null;
}

/** A service that answers every request with *status* and a stored building. */
function serviceAnswering(status: number) {
  const reply = status === 200 ? { state: "out_of_date", values: VALUES } : { detail: "No." };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(reply), { status, headers: { "Content-Type": "application/json" } })));
}

test("a saved building tells the workspace, which reads the stage status again: the analysis is then out of date", async () => {
  serviceAnswering(200);
  const onSaved = vi.fn();
  rendered = renderForTest(inProjectSession(<Probe onSaved={onSaved} />));
  act(() => latest!.change(VALUES));
  await settle();
  expect(onSaved).toHaveBeenCalledTimes(1);
});

test("a save the service refuses changes nothing, so nothing is read again", async () => {
  serviceAnswering(500);
  const onSaved = vi.fn();
  rendered = renderForTest(inProjectSession(<Probe onSaved={onSaved} />));
  act(() => latest!.change(VALUES));
  await settle();
  expect(onSaved).not.toHaveBeenCalled();
});
