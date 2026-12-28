// The project's picture on the start screen: when it is drawn and sent, and what counts as a change of it.
import { act } from "react";
import * as THREE from "three";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ProjectSessionContext, type ProjectSession } from "../api_client/project_session";
import type { ReportGeometry } from "../outputs/report_pictures";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { PICTURE_DELAY_MILLISECONDS, pictureFingerprint, useProjectPicture } from "./use_project_picture";

const painter = vi.hoisted(() => ({ overview: vi.fn((): string | null => "data:image/jpeg;base64,"), dispose: vi.fn() }));
vi.mock("../outputs/report_pictures", () => ({ openReportPainter: () => painter }));
vi.mock("../outputs/small_jpeg", () => ({ smallJpeg: async () => new Blob(["jpeg"], { type: "image/jpeg" }) }));

const triangle = (x: number) => new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array([0, 0, 0, x, 0, 0, 0, 1, 0]), 3));
const EMPTY: ReportGeometry = {
  origin: [0, 0, 0], northDegrees: 0, hemisphere: null, maxVolume: null, baseVolume: null, testSurfaces: null, testSurfaceSets: [], distantFeatures: [], context: null, terrain: null,
  envelope: null, massing: null, massingRoom: null, massingReceived: null, massingOutside: null, carvedByCriterion: null, view: null,
};
const SITE: ReportGeometry = { ...EMPTY, maxVolume: triangle(1) };

let rendered: RenderedOverlay | null = null;
let sent: string[] = [];
let refuses = false;

beforeEach(() => {
  vi.useFakeTimers();
  sent = [];
  refuses = false;
  vi.stubGlobal("fetch", vi.fn(async (address: string, { method }: RequestInit) => {
    sent.push(`${method} ${address}`);
    return new Response(null, { status: refuses ? 404 : 204 });
  }));
});

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

function Picture({ geometry, stored, waits }: { geometry: ReportGeometry; stored: string | null; waits: boolean }) {
  useProjectPicture(geometry, stored, waits, false);
  return null;
}

const SESSION: ProjectSession = { token: "token", project: "Plot 7", onServiceProblem: () => {} };
const page = (geometry: ReportGeometry, stored: string | null = null, waits = false) => (
  <ProjectSessionContext value={SESSION}><Picture geometry={geometry} stored={stored} waits={waits} /></ProjectSessionContext>
);
const pass = (milliseconds = PICTURE_DELAY_MILLISECONDS) => act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });
const addressOf = (geometry: ReportGeometry) => `PUT /api/projects/Plot%207/picture/${pictureFingerprint(geometry, geometry.view, false)}`;

test("a moment after the model is read the picture is drawn and sent once, and again only when what it shows changes", async () => {
  rendered = renderForTest(page(SITE, null, true));
  await pass();
  expect(sent).toEqual([]);                     // still being read
  rendered.rerender(page(SITE));
  await pass(PICTURE_DELAY_MILLISECONDS - 100);
  expect(sent).toEqual([]);
  await pass(100);
  expect(sent).toEqual([addressOf(SITE)]);
  rendered.rerender(page({ ...SITE, maxVolume: triangle(1) }));      // read again, the same
  await pass();
  expect(sent).toHaveLength(1);
  const moved = { ...SITE, maxVolume: triangle(2) };
  rendered.rerender(page(moved));
  await pass();
  expect(sent).toEqual([addressOf(SITE), addressOf(moved)]);
  expect(painter.dispose).toHaveBeenCalledTimes(2);
});

test("a project left as it was, an empty one and one closed at once draw nothing", async () => {
  rendered = renderForTest(page(SITE, pictureFingerprint(SITE, null, false)));
  await pass();
  rendered.rerender(page(EMPTY));
  await pass();
  rendered.rerender(page({ ...SITE, maxVolume: triangle(3) }));
  rendered.unmount();
  rendered = null;
  await pass();
  expect(sent).toEqual([]);
  expect(painter.overview).not.toHaveBeenCalled();
});

test("a drawing that fails sends nothing; a refused picture is sent again with the next change", async () => {
  painter.overview.mockImplementationOnce(() => { throw new Error("context lost"); });
  rendered = renderForTest(page(SITE));
  await pass();
  expect(sent).toEqual([]);
  expect(painter.dispose).toHaveBeenCalledOnce();
  refuses = true;
  rendered.rerender(page({ ...SITE, terrain: triangle(4) }));
  await pass();
  refuses = false;
  rendered.rerender(page({ ...SITE, terrain: triangle(4) }));
  await pass();
  expect(sent).toHaveLength(2);
});

test("the fingerprint follows what is drawn: the furthest result, the surroundings, the view and the side of the sun", () => {
  const view = { position: [10, 0, 10] as [number, number, number], target: [0, 0, 0] as [number, number, number] };
  const built = { ...SITE, massing: triangle(5) };
  const ofSite = pictureFingerprint(SITE, null, false);
  expect(ofSite).toMatch(/^[0-9a-f]{16}$/);
  expect(pictureFingerprint({ ...SITE, testSurfaces: triangle(1) }, null, false)).not.toBe(ofSite);
  expect(pictureFingerprint({ ...SITE, context: triangle(1) }, null, false)).not.toBe(ofSite);
  expect(pictureFingerprint({ ...SITE, terrain: triangle(1) }, null, false)).not.toBe(pictureFingerprint({ ...SITE, context: triangle(1) }, null, false));
  expect(pictureFingerprint(SITE, view, false)).not.toBe(ofSite);
  expect(pictureFingerprint(SITE, null, true)).not.toBe(ofSite);                     // the sun is in the north
  expect(pictureFingerprint({ ...SITE, northDegrees: 20 }, null, false)).not.toBe(ofSite);
  expect(pictureFingerprint({ ...built, envelope: triangle(6), maxVolume: triangle(7) }, null, false)).toBe(pictureFingerprint(built, null, false));
});
