import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { ViewFeatureJson, ViewFeaturesBody, ViewFeaturesReply } from "../api_client/client";
import { messages } from "../messages";
import { renderForTest, settle, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { useViewFeatures, type ViewFeaturesHook } from "./use_view_features";

const feature = (id: number, name: string): ViewFeatureJson => ({ id, name, colour: "#3d85c6", squares: [], starts_at_m: null, level_m: null });
const A = feature(1, "A");
const B = feature(2, "B");
const C = feature(3, "C");

/** A service whose answers a test scripts: what GET gives (or a failure), and for each PUT a refusal, a network error or acceptance. */
class Service {
  stored: ViewFeatureJson[] = [A];
  readonly puts: ViewFeaturesBody[] = [];
  getFails = false;
  /** The way the PUTs go, in order; accepted when the list runs out. */
  putOutcomes: ("refuse" | "network" | "accept")[] = [];
  answer = async (_address: string, init?: RequestInit): Promise<Response> => {
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as ViewFeaturesBody;
      this.puts.push(body);
      const way = this.putOutcomes.shift() ?? "accept";
      if (way === "network") throw new TypeError("network down");
      if (way === "refuse") return new Response(JSON.stringify({ detail: "Two view features are called A." }), { status: 422 });
      this.stored = body.features;
    } else if (this.getFails) throw new TypeError("network down");
    const reply: ViewFeaturesReply = { features: this.stored, eye_height_m: null, next_id: 10 };
    return new Response(JSON.stringify(reply), { status: 200 });
  };
}

let service = new Service();
let rendered: RenderedOverlay | null = null;
let hook: ViewFeaturesHook;
const saved = vi.fn();
function Probe() {
  hook = useViewFeatures("t", "p", saved);
  return null;
}
beforeEach(() => {
  saved.mockClear();
  service = new Service();
  vi.stubGlobal("fetch", vi.fn(service.answer));
});
afterEach(() => { rendered?.unmount(); rendered = null; vi.unstubAllGlobals(); });

const names = () => hook.features.map((one) => one.name);
async function mount() {
  rendered = renderForTest(<Probe />);
  await settle();
}
const change = (features: ViewFeatureJson[]) => act(() => hook.change({ features }));

test("a change before the list is read, or after a read that failed, is ignored: nothing is sent", async () => {
  service.getFails = true;
  await mount();
  expect(hook.loaded).toBe(false);
  expect(hook.problem).toBe(messages.viewFeaturesNotLoaded);
  change([B]);
  await settle();
  expect(service.puts).toEqual([]);
  expect(names()).toEqual([]);
});

test("reload reads again and, once the list is in, changes are saved", async () => {
  service.getFails = true;
  await mount();
  service.getFails = false;
  act(() => hook.reload());
  expect(hook.problem).toBeNull();
  await settle();
  expect(hook.loaded).toBe(true);
  expect(names()).toEqual(["A"]);
  change([A, B]);
  await settle();
  expect(service.puts.map((body) => body.features.map((one) => one.name))).toEqual([["A", "B"]]);
});

test("two quick changes both accepted: two saves in order, and the screen ends on the second reply", async () => {
  await mount();
  change([A, B]);
  change([A, B, C]);
  expect(names()).toEqual(["A", "B", "C"]);
  await settle();
  expect(service.puts.map((body) => body.features.map((one) => one.name))).toEqual([["A", "B"], ["A", "B", "C"]]);
  expect(names()).toEqual(["A", "B", "C"]);
  expect(hook.problem).toBeNull();
  expect(hook.nextId).toBe(10);
});

test("a refused save with a later change pending: no further save, the confirmed list is shown, and the refusal's text", async () => {
  await mount();
  service.putOutcomes = ["refuse"];
  change([A, B]);
  change([A, B, C]);
  await settle();
  expect(service.puts).toHaveLength(1);
  expect(names()).toEqual(["A"]);
  expect(hook.problem).toBe("Two view features are called A.");
  expect(service.stored).toEqual([A]);
  expect(hook.revertCount).toBe(1);             // the window drops its undo steps
});

test("a save that does not reach the service: the same, with the app's failure text", async () => {
  await mount();
  service.putOutcomes = ["network"];
  change([A, B]);
  change([A, B, C]);
  await settle();
  expect(service.puts).toHaveLength(1);
  expect(names()).toEqual(["A"]);
  expect(hook.problem).toBe(messages.requestDidNotReachEngine);
});

test("after a failure the next change saves again, and the text goes", async () => {
  await mount();
  service.putOutcomes = ["refuse"];
  change([A, B]);
  await settle();
  expect(hook.problem).not.toBeNull();
  change([A, C]);
  await settle();
  expect(service.puts).toHaveLength(2);
  expect(service.stored.map((one) => one.name)).toEqual(["A", "C"]);
  expect(names()).toEqual(["A", "C"]);
  expect(hook.problem).toBeNull();
});

test("every save the service accepts is told to the caller, and one it refuses or loses is not", async () => {
  await mount();
  expect(saved).not.toHaveBeenCalled();
  change([A, B]);
  await settle();
  expect(saved).toHaveBeenCalledTimes(1);
  service.putOutcomes = ["refuse", "network"];
  change([A, B, C]);
  await settle();
  change([B]);
  await settle();
  expect(saved).toHaveBeenCalledTimes(1);
  change([A]);
  await settle();
  expect(saved).toHaveBeenCalledTimes(2);
});
