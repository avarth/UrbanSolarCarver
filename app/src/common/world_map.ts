// The arithmetic of the Location group's world map (WorldMapDialog.tsx), as plain functions. The map is drawn in plain latitude
// and longitude (an equirectangular map: a degree is as wide as it is tall everywhere), so a point of the picture gives its
// coordinates by one subtraction and one division. A view is the coordinates at the middle of the picture and the scale.

/** The picture, in the units the SVG is drawn in (its viewBox). */
export const MAP_WIDTH = 720;
export const MAP_HEIGHT = 360;
/** Pixels per degree: the whole world fills the picture at the least, and a pixel is about 1 km at the most. */
export const LEAST_SCALE = MAP_WIDTH / 360;
export const MOST_SCALE = 128;
/** The scale the map opens at around a location already set: about 45 degrees across. */
export const SCALE_AROUND_A_LOCATION = 16;
/** From this scale on the listed cities are drawn. */
export const CITIES_FROM_SCALE = 12;

export interface MapView {
  centreLatitude: number;
  centreLongitude: number;
  /** Pixels per degree. */
  scale: number;
}

export interface MapPoint {
  latitude: number;
  longitude: number;
}

export const WHOLE_WORLD: MapView = { centreLatitude: 0, centreLongitude: 0, scale: LEAST_SCALE };

const within = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

/** *view* with its scale inside the limits and its middle moved so that the picture shows nothing beyond the poles or the date line. */
export function viewInsideTheWorld(view: MapView): MapView {
  const scale = within(view.scale, LEAST_SCALE, MOST_SCALE);
  const halfWidth = MAP_WIDTH / 2 / scale, halfHeight = MAP_HEIGHT / 2 / scale;
  return {
    scale,
    centreLongitude: halfWidth >= 180 ? 0 : within(view.centreLongitude, -180 + halfWidth, 180 - halfWidth),
    centreLatitude: halfHeight >= 90 ? 0 : within(view.centreLatitude, -90 + halfHeight, 90 - halfHeight),
  };
}

/** The view the map opens with: around *location* when there is one, else the whole world. */
export function openingView(location: MapPoint | null): MapView {
  if (location === null) return WHOLE_WORLD;
  return viewInsideTheWorld({ centreLatitude: location.latitude, centreLongitude: location.longitude, scale: SCALE_AROUND_A_LOCATION });
}

/** The coordinates under the point (*x*, *y*) of the picture, unrounded; they can lie beyond the world's edge. */
export function coordinatesAt(view: MapView, x: number, y: number): MapPoint {
  return {
    longitude: view.centreLongitude + (x - MAP_WIDTH / 2) / view.scale,
    latitude: view.centreLatitude - (y - MAP_HEIGHT / 2) / view.scale,
  };
}

/** Where in the picture the coordinates are drawn. */
export function positionOf(view: MapView, { latitude, longitude }: MapPoint): { x: number; y: number } {
  return {
    x: MAP_WIDTH / 2 + (longitude - view.centreLongitude) * view.scale,
    y: MAP_HEIGHT / 2 - (latitude - view.centreLatitude) * view.scale,
  };
}

/**
 * The location a click at (*x*, *y*) takes: its coordinates to two decimals (about 1 km, finer than a pixel of the map at its
 * closest), or null for a click beyond the poles or the date line.
 */
export function locationAt(view: MapView, x: number, y: number): MapPoint | null {
  const { latitude, longitude } = coordinatesAt(view, x, y);
  if (Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null;
  const rounded = (value: number) => Math.round(value * 100) / 100 || 0;      // no -0
  return { latitude: rounded(latitude), longitude: rounded(longitude) };
}

/** *view* at *factor* times its scale, the coordinates under (*x*, *y*) staying under it (as far as the world's edge allows). */
export function zoomedAbout(view: MapView, x: number, y: number, factor: number): MapView {
  const scale = within(view.scale * factor, LEAST_SCALE, MOST_SCALE);
  const fixed = coordinatesAt(view, x, y);
  return viewInsideTheWorld({
    scale,
    centreLongitude: fixed.longitude - (x - MAP_WIDTH / 2) / scale,
    centreLatitude: fixed.latitude + (y - MAP_HEIGHT / 2) / scale,
  });
}

/** *view* with the picture dragged by (*dx*, *dy*) pixels: the map follows the pointer. */
export function draggedBy(view: MapView, dx: number, dy: number): MapView {
  return viewInsideTheWorld({
    scale: view.scale,
    centreLongitude: view.centreLongitude - dx / view.scale,
    centreLatitude: view.centreLatitude + dy / view.scale,
  });
}

/** Whether the coordinates are inside the picture. */
export function isInView(view: MapView, point: MapPoint): boolean {
  const { x, y } = positionOf(view, point);
  return x >= 0 && x <= MAP_WIDTH && y >= 0 && y <= MAP_HEIGHT;
}

/**
 * The outline as one SVG path in map units: x is the longitude and y the latitude turned over (north up), so the path is
 * written once and each view is only a transform of it. *rings* as the service gives them: longitude, latitude, longitude, ...
 */
export function outlinePath(rings: readonly (readonly number[])[]): string {
  const parts: string[] = [];
  for (const ring of rings) {
    for (let index = 0; index + 1 < ring.length; index += 2) {
      parts.push(`${index === 0 ? "M" : "L"}${ring[index]} ${-ring[index + 1]}`);
    }
    parts.push("Z");
  }
  return parts.join("");
}
