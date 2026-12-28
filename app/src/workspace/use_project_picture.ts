// The picture of the project on its tile of the start screen. It is drawn by itself while the project is open, a moment after what it shows
// was read or changed, outside the window with the report's painter, so the view on screen does not move. It shows the furthest the project
// has come: the massing, else the envelope, else the sites with their test surfaces, from the report's view when the user chose one. The
// service keeps it with the fingerprint of what it shows, so a project opened and left as it was draws nothing.
import { useEffect, useEffectEvent, useRef } from "react";
import type * as THREE from "three";
import { reportServiceProblem, saveProjectPicture } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { openReportPainter, type ReportGeometry } from "../outputs/report_pictures";
import { smallJpeg } from "../outputs/small_jpeg";
import type { CameraView } from "../viewer/scene";

/** Long enough that a drag of a site or a run of quick changes draws one picture. */
export const PICTURE_DELAY_MILLISECONDS = 1500;
const PICTURE_WIDTH = 960, PICTURE_HEIGHT = 576;      // the newest project's tile is large; the shape of the report's pictures, whose views fit it
/** Raised when the pictures are drawn another way, so every project gets a new one. */
const DRAWING_VERSION = 5;

/** What the picture shows of the geometry the painter takes. */
export type PicturedGeometry = Pick<ReportGeometry, "maxVolume" | "testSurfaces" | "context" | "terrain" | "envelope" | "massing" | "massingReceived" | "northDegrees">;

/** Two 32-bit hashes (cyrb53's mixing) taken over whole numbers, as 16 hexadecimal digits. */
class Fingerprint {
  private first = 0xdeadbeef;
  private second = 0x41c6ce57;
  add(numbers: ArrayLike<number>): void {
    let { first, second } = this;
    for (let at = 0; at < numbers.length; at += 1) {
      first = Math.imul(first ^ numbers[at], 2654435761);
      second = Math.imul(second ^ numbers[at], 1597334677);
      first ^= first >>> 15;
      second ^= second >>> 13;
    }
    this.first = first;
    this.second = second;
  }
  digits(): string {
    return [this.first, this.second].map((half) => (half >>> 0).toString(16).padStart(8, "0")).join("");
  }
}

/** The fingerprint of the picture of *geometry* from *view*, lit by the sun of its hemisphere: the same for the same meshes, view and
 *  sun, in any session. */
export function pictureFingerprint(geometry: PicturedGeometry, view: CameraView | null, southern: boolean): string {
  const fingerprint = new Fingerprint();
  fingerprint.add([DRAWING_VERSION, southern ? 1 : 0, Math.round(geometry.northDegrees * 10)]);
  // Only the furthest result is drawn, so a change of what it replaces draws nothing
  const { maxVolume, testSurfaces, context, terrain, envelope, massing, massingReceived } = geometry;
  const drawn: (THREE.BufferGeometry | null)[] = massing !== null ? [null, null, null, massing, massingReceived]
    : envelope !== null ? [maxVolume, null, envelope, null, null] : [maxVolume, testSurfaces, null, null, null];
  for (const mesh of [...drawn, context, terrain]) {
    const position = mesh?.getAttribute("position");
    fingerprint.add([position?.count ?? -1]);
    if (position === undefined) continue;
    const { array } = position;
    fingerprint.add(array instanceof Float32Array ? new Uint32Array(array.buffer, array.byteOffset, array.length) : array);
    const index = mesh!.getIndex();
    if (index !== null) fingerprint.add(index.array);
  }
  if (view !== null) fingerprint.add([...view.position, ...view.target].map((coordinate) => Math.round(coordinate * 100)));
  return fingerprint.digits();
}

/**
 * Keeps the project's picture up to date. *stored*: the fingerprint of the one the service has; *waits*: what it shows is still being
 * read, or a run is active. *southern*: the site is south of the equator, where the sun is in the north.
 */
export function useProjectPicture(geometry: ReportGeometry, stored: string | null, waits: boolean, southern: boolean): void {
  const { token, project, onServiceProblem } = useProjectSession();
  const current = useRef(stored);
  const { maxVolume, testSurfaces, context, terrain, envelope, massing, massingReceived, northDegrees, view } = geometry;

  const draw = useEffectEvent(async () => {
    const fingerprint = pictureFingerprint(geometry, view, southern);
    if (fingerprint === current.current) return;
    let picture: Blob;
    try {
      const painter = openReportPainter(geometry);
      if (painter === null) return;
      let drawn: string | null;
      try {
        drawn = painter.overview(southern);
      } finally {
        painter.dispose();
      }
      if (drawn === null) return;
      picture = await smallJpeg(drawn, PICTURE_WIDTH, PICTURE_HEIGHT);
    } catch {
      return;       // the tile keeps the picture it has
    }
    try {
      await saveProjectPicture(token, project, fingerprint, picture);
      current.current = fingerprint;
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);     // a refusal (the project was renamed or deleted meanwhile) needs no word
    }
  });

  const viewKey = view === null ? "" : [...view.position, ...view.target].join();
  useEffect(() => {
    if (waits || (maxVolume === null && context === null && terrain === null)) return;
    const timer = window.setTimeout(() => void draw(), PICTURE_DELAY_MILLISECONDS);
    return () => window.clearTimeout(timer);
  }, [waits, maxVolume, testSurfaces, context, terrain, envelope, massing, massingReceived, northDegrees, southern, viewKey]);
}
