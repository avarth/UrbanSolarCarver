// The volume of a site or a drawn block as the view draws it while its row is pointed at: walls from each
// ring vertex's elevation to a flat top at the lowest vertex plus the height, as the engine builds it (docs/ui.md, "The rule"), the
// holes cut through. The bottom is the outline triangulated at its vertices' elevations, close enough to the engine's membrane ground
// for a highlight. It is built here, from what the app already holds, so pointing at a row sends no request.
import * as THREE from "three";
import type { Point3 } from "../viewer/local_origin";
import { allPoints, holesOf, outlinePoints, type Site, type SitePoint } from "./site_geometry";

/** The volume of *site* with *height* above its lowest vertex, in local coordinates (less *origin*). */
export function siteVolumeGeometry(site: Pick<Site, "points" | "holes">, height: number, origin: Point3): THREE.BufferGeometry {
  const outline = outlinePoints(site.points);
  const holes = holesOf(site).map(outlinePoints);
  const top = Math.min(...allPoints(site).map((point) => point[2])) + height;
  const positions: number[] = [];
  const corner = (x: number, y: number, z: number) => positions.push(x - origin[0], y - origin[1], z - origin[2]);

  // The top and the bottom: one triangulation of the outline and its holes, at the top's height and at the vertices' own
  const rings = [outline, ...holes];
  const ringPoints: SitePoint[] = rings.flat();
  const triangles = THREE.ShapeUtils.triangulateShape(outline.map(([x, y]) => new THREE.Vector2(x, y)),
                                                      holes.map((hole) => hole.map(([x, y]) => new THREE.Vector2(x, y))));
  for (const [a, b, c] of triangles) {
    for (const i of [a, b, c]) corner(ringPoints[i][0], ringPoints[i][1], top);
    for (const i of [a, c, b]) corner(ringPoints[i][0], ringPoints[i][1], ringPoints[i][2]);
  }

  // A wall up every edge of every ring
  for (const ring of rings) {
    ring.forEach((start, index) => {
      const end = ring[(index + 1) % ring.length];
      corner(start[0], start[1], start[2]);
      corner(end[0], end[1], end[2]);
      corner(end[0], end[1], top);
      corner(start[0], start[1], start[2]);
      corner(end[0], end[1], top);
      corner(start[0], start[1], top);
    });
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geometry.computeVertexNormals();
  return geometry;
}
