// The view of the project report's 3D pictures: the app's first view, or one the user chose in Outputs (project.json report_view, in the
// model's coordinates). Shown at once, and put back when the service refuses it.
import { useState } from "react";
import { reportServiceProblem, setReportView, type ProjectDetail, type ReportView } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { messages } from "../messages";
import type { Point3 } from "../viewer/local_origin";
import { FIRST_VIEW_DIRECTION, type CameraView } from "../viewer/scene";
import { COMPASS_ORIENTATIONS } from "./orientations";

/** A view steeper than this is seen from above, whatever its side. */
const FROM_ABOVE_DEGREES = 75;

const moved = (point: Point3, by: Point3, sign: 1 | -1): Point3 => [point[0] + sign * by[0], point[1] + sign * by[1], point[2] + sign * by[2]];

/** *view* of the scene, whose local origin is *origin*, in the model's coordinates; and back. */
export const modelViewOf = (view: CameraView, origin: Point3): ReportView => ({ position: moved(view.position, origin, 1), target: moved(view.target, origin, 1) });
export const sceneViewOf = (view: ReportView, origin: Point3): CameraView => ({ position: moved(view.position, origin, -1), target: moved(view.target, origin, -1) });

/** The side *view* is seen from, in words; null: the standard view. *northDegrees*: the project's north, clockwise from +y. */
export function reportViewWords(view: ReportView | null, northDegrees: number): string {
  const [x, y, z] = view === null ? FIRST_VIEW_DIRECTION.toArray() : moved(view.position, view.target, -1);
  if ((Math.atan2(z, Math.hypot(x, y)) * 180) / Math.PI > FROM_ABOVE_DEGREES) return messages.reportViewFromAbove;
  const azimuth = (Math.atan2(x, y) * 180) / Math.PI - northDegrees;
  const side = COMPASS_ORIENTATIONS[Math.floor((azimuth + 720 + 22.5) / 45) % 8];
  return messages.reportViewFrom(messages.report.orientationNames[side].toLowerCase());
}

export function useReportView(project: ProjectDetail): [ReportView | null, (view: ReportView | null) => void] {
  const { token, onServiceProblem } = useProjectSession();
  const [view, setView] = useState<ReportView | null>(project.report_view ?? null);
  const change = (next: ReportView | null) => {
    const before = view;
    setView(next);
    setReportView(token, project.name, next).catch((error: unknown) => {
      if (!reportServiceProblem(error, onServiceProblem)) setView((shown) => (shown === next ? before : shown));
    });
  };
  return [view, change];
}
