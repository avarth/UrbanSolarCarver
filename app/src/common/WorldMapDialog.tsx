// The world map of the Location group: a window with the outlines of the countries, drawn from a file that comes with the app
// (no tiles, no network), to point at the place of the project. A click places the location; the wheel zooms about the pointer
// and a drag moves the map, from the whole world down to about 1 km a pixel. When zoomed in, the listed cities are drawn to find
// one's way. "Use this location" hands the point to the Location group, which fills the latitude, the longitude and a time zone
// (city_search.ts, timeZoneOfMapPoint). The arithmetic is in world_map.ts.
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent as ReactMouseEvent } from "react";
import { messages } from "../messages";
import { nearestCity, TIME_ZONE_FROM_CITY_WITHIN_KM, type City } from "../settings_form/city_search";
import { coordinatesText } from "../settings_form/site_location";
import { DialogFrame } from "./dialogs";
import {
  CITIES_FROM_SCALE, draggedBy, isInView, locationAt, MAP_HEIGHT, MAP_WIDTH, openingView, outlinePath, positionOf, viewInsideTheWorld, WHOLE_WORLD,
  zoomedAbout,
  type MapPoint, type MapView,
} from "./world_map";
import "./world_map.css";

/** The pointer has to move this far (pixels) with the button down for a drag; less is a click. */
const DRAG_FROM_PIXELS = 4;
const ZOOM_STEP = 2;
/** One turn of the wheel zooms by this. */
const WHEEL_ZOOM_STEP = 1.25;
/** An arrow key moves the map by this many pixels. */
const KEY_PAN_PIXELS = 40;
/** At most this many cities are drawn, the largest of those in view; the first of them with their names. */
const CITIES_DRAWN_AT_MOST = 120;
const CITIES_NAMED_AT_MOST = 24;
const CROSS_ARM = 9;

interface WorldMapDialogProps {
  /** The rings of the outline; null until the service has handed them over. */
  outline: readonly (readonly number[])[] | null;
  outlineFailed: boolean;
  /** The city list; null while it is not here (the map works without it). */
  cities: readonly City[] | null;
  /** The location set now, which the map opens around; null without one. */
  current: MapPoint | null;
  onUse: (point: MapPoint) => void;
  onClose: () => void;
}

/** "38.25° N, 21.73° E · 3 km from Patra, Greece", or the coordinates alone when no listed city is within 100 km. */
function pointText(point: MapPoint, cities: readonly City[] | null): string {
  const coordinates = coordinatesText(point.latitude, point.longitude);
  const near = cities === null ? null : nearestCity(cities, point.latitude, point.longitude, TIME_ZONE_FROM_CITY_WITHIN_KM);
  return near === null ? coordinates : messages.mapPointNearCity(coordinates, Math.round(near.distanceKm), near.city.name, near.city.country);
}

export function WorldMapDialog({ outline, outlineFailed, cities, current, onUse, onClose }: WorldMapDialogProps) {
  const [view, setView] = useState<MapView>(() => openingView(current));
  const [picked, setPicked] = useState<MapPoint | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  // The button went down here (picture units) and whether the pointer has moved far enough since for a drag.
  const press = useRef<{ x: number; y: number; dragged: boolean } | null>(null);
  const helpId = useId();
  const path = useMemo(() => (outline === null ? "" : outlinePath(outline)), [outline]);

  /** The pointer's place in picture units: the SVG is drawn at the width the window gives it. */
  const placeOf = (event: { clientX: number; clientY: number }) => {
    const box = svg.current!.getBoundingClientRect();
    const drawnScale = box.width > 0 ? MAP_WIDTH / box.width : 1;
    return { x: (event.clientX - box.left) * drawnScale, y: (event.clientY - box.top) * drawnScale };
  };

  // The wheel zooms the map and must not scroll the window: React's wheel handler cannot refuse the scroll, a listener can.
  useEffect(() => {
    const element = svg.current!;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const { x, y } = placeOf(event);
      setView((before) => zoomedAbout(before, x, y, event.deltaY < 0 ? WHEEL_ZOOM_STEP : 1 / WHEEL_ZOOM_STEP));
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, []);

  const onMouseDown = (event: ReactMouseEvent) => {
    if (event.button !== 0) return;
    press.current = { ...placeOf(event), dragged: false };
  };
  const onMouseMove = (event: ReactMouseEvent) => {
    const pressed = press.current;
    if (pressed === null) return;
    const { x, y } = placeOf(event);
    if (!pressed.dragged && Math.hypot(x - pressed.x, y - pressed.y) < DRAG_FROM_PIXELS) return;
    setView((before) => draggedBy(before, x - pressed.x, y - pressed.y));
    press.current = { x, y, dragged: true };
  };
  const onMouseUp = (event: ReactMouseEvent) => {
    const pressed = press.current;
    press.current = null;
    if (pressed === null || pressed.dragged) return;
    const { x, y } = placeOf(event);
    const location = locationAt(view, x, y);
    if (location !== null) setPicked(location);
  };
  // The buttons and the keys zoom towards the placed location, brought to the middle first, so that zooming in after a click
  // on the whole world closes in on the place meant; with none placed, about the middle of the picture.
  const zoomAtCentre = (factor: number) => setView((before) => {
    const around = picked === null ? before : viewInsideTheWorld({ ...before, centreLatitude: picked.latitude, centreLongitude: picked.longitude });
    return zoomedAbout(around, MAP_WIDTH / 2, MAP_HEIGHT / 2, factor);
  });
  const onKeyDown = (event: KeyboardEvent) => {
    const pans: Record<string, [number, number]> = {
      ArrowLeft: [KEY_PAN_PIXELS, 0], ArrowRight: [-KEY_PAN_PIXELS, 0], ArrowUp: [0, KEY_PAN_PIXELS], ArrowDown: [0, -KEY_PAN_PIXELS],
    };
    if (event.key in pans) {
      const [dx, dy] = pans[event.key];
      setView((before) => draggedBy(before, dx, dy));
    } else if (event.key === "+" || event.key === "=") {
      zoomAtCentre(ZOOM_STEP);
    } else if (event.key === "-" || event.key === "−") {
      zoomAtCentre(1 / ZOOM_STEP);
    } else if (event.key === "Enter" || event.key === " ") {
      setPicked(locationAt(view, MAP_WIDTH / 2, MAP_HEIGHT / 2));
    } else {
      return;
    }
    event.preventDefault();
  };

  // The cities in view, the largest first (the list's order), once the map is close enough for them to help.
  const citiesDrawn = useMemo(() => {
    if (cities === null || view.scale < CITIES_FROM_SCALE) return [];
    const drawn: City[] = [];
    for (const city of cities) {
      if (!isInView(view, city)) continue;
      drawn.push(city);
      if (drawn.length === CITIES_DRAWN_AT_MOST) break;
    }
    return drawn;
  }, [cities, view]);

  const use = () => {
    if (picked !== null) onUse(picked);
  };
  const pickedAt = picked === null ? null : positionOf(view, picked);
  const currentAt = current === null ? null : positionOf(view, current);
  return (
    <DialogFrame title={messages.worldMapTitle} busy={false} onClose={onClose} closeLabel={messages.closeWorldMap} className="world-map-dialog"
                 describedBy={helpId}>
      <p id={helpId} className="setting-note">{messages.worldMapHelp}</p>
      <div className="world-map-frame">
        <svg ref={svg} className="world-map" viewBox={`0 0 ${MAP_WIDTH} ${MAP_HEIGHT}`} role="application" aria-label={messages.worldMap} tabIndex={0}
             onMouseDown={onMouseDown} onMouseMove={onMouseMove} onMouseUp={onMouseUp} onMouseLeave={() => { press.current = null; }}
             onKeyDown={onKeyDown}>
          <rect className="world-map-sea" width={MAP_WIDTH} height={MAP_HEIGHT} />
          <g transform={`translate(${MAP_WIDTH / 2 - view.centreLongitude * view.scale} ${MAP_HEIGHT / 2 + view.centreLatitude * view.scale}) scale(${view.scale})`}>
            <path className="world-map-land" d={path} fillRule="evenodd" vectorEffect="non-scaling-stroke" />
          </g>
          {citiesDrawn.map((city, index) => {
            const { x, y } = positionOf(view, city);
            return (
              <g key={`${city.name}|${city.country}|${city.latitude}|${city.longitude}`} className="world-map-city">
                <circle cx={x} cy={y} r={index < CITIES_NAMED_AT_MOST ? 2.5 : 1.5} />
                {index < CITIES_NAMED_AT_MOST && <text x={x + 5} y={y + 3.5}>{city.name}</text>}
              </g>
            );
          })}
          {currentAt !== null && <circle className="world-map-current" cx={currentAt.x} cy={currentAt.y} r={6} />}
          {pickedAt !== null && (
            <g className="world-map-picked" data-latitude={picked!.latitude} data-longitude={picked!.longitude}>
              <line x1={pickedAt.x - CROSS_ARM} y1={pickedAt.y} x2={pickedAt.x + CROSS_ARM} y2={pickedAt.y} />
              <line x1={pickedAt.x} y1={pickedAt.y - CROSS_ARM} x2={pickedAt.x} y2={pickedAt.y + CROSS_ARM} />
            </g>
          )}
        </svg>
        <div className="world-map-zoom">
          <button type="button" className="secondary-button" aria-label={messages.zoomIn} title={messages.zoomIn} onClick={() => zoomAtCentre(ZOOM_STEP)}>+</button>
          <button type="button" className="secondary-button" aria-label={messages.zoomOut} title={messages.zoomOut} onClick={() => zoomAtCentre(1 / ZOOM_STEP)}>−</button>
          <button type="button" className="secondary-button" onClick={() => setView(WHOLE_WORLD)}>{messages.wholeWorld}</button>
        </div>
        {outline === null && <p className="world-map-waiting">{outlineFailed ? messages.worldMapFailed : messages.worldMapLoading}</p>}
      </div>
      <p className="world-map-point" role="status">{picked === null ? messages.noMapPointYet : pointText(picked, cities)}</p>
      <div className="project-dialog-buttons">
        <button type="button" className="secondary-button" onClick={onClose}>{messages.cancel}</button>
        <button type="button" className="primary-button" disabled={picked === null} onClick={use}>{messages.useThisLocation}</button>
      </div>
    </DialogFrame>
  );
}
