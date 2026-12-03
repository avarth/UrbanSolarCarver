// The alignment maths of the base image: where a picture of the user's own map or plan lies in the model plan. All functions are
// pure. Model points are in the model's metres; image pixels have u to the right and v down from the top left corner.
// With s = metres_per_pixel and turn = turn_deg (clockwise from +Y to the image's up direction), the image's up is
// (sin turn, cos turn) and its right is (cos turn, -sin turn) in the plan. A pixel lies a = (u - width/2) * s along right and
// b = (height/2 - v) * s along up from the image centre. north_deg is clockwise from +Y to north, as in viewer/compass.ts.

export interface Alignment { centre_x: number; centre_y: number; metres_per_pixel: number; turn_deg: number }
export interface ImageSize { width: number; height: number }   // pixels, from the decoded bitmap
export type PlanPoint = [number, number];
export type PixelPoint = [number, number];
export type Refusal = { refused: string };                     // a sentence for the tool's bar

export const TOO_CLOSE_PIXELS = 2;      // two image clicks nearer than this are one point
export const TOO_CLOSE_METRES = 0.01;   // two model clicks nearer than this are one point

const DEGREES = Math.PI / 180;
const START_WIDTH_PER_LONGEST_SIDE = 3;   // the starting image is 3 times the longest side of the model's bounds wide
const START_LONGEST_SIDE_WITHOUT_MODEL = 100;   // metres, when there is nothing to fit the image to

const PIXELS_TOO_CLOSE: Refusal = { refused: "The two points on the image are too close together. Pick two points further apart." };
const POINTS_TOO_CLOSE: Refusal = { refused: "The two points in the model are too close together. Pick two points further apart." };
const LENGTH_NOT_POSITIVE: Refusal = { refused: "The length must be a number above zero." };

/** Any angle in degrees as the equal angle in (-180, 180]. */
export function normalisedTurn(degrees: number): number {
  const wrapped = ((degrees % 360) + 360) % 360;
  return wrapped > 180 ? wrapped - 360 : wrapped;
}

/** The north_deg, in [0, 360), for which this image's top is north (shown turn 0). */
export function northFromImage(alignment: Alignment): number {
  return ((alignment.turn_deg % 360) + 360) % 360;
}

/** northFromImage as the north setting stores it: 2 decimals, and 0 where the rounding reaches 360 (north stays in [0, 360)). */
export function northSettingFromImage(alignment: Alignment): number {
  const rounded = Math.round(northFromImage(alignment) * 100) / 100;
  return rounded >= 360 ? 0 : rounded;
}

/** The turn the user sees: the stored turn less north, in (-180, 180]. */
export function shownTurn(alignment: Alignment, northDeg: number): number {
  return normalisedTurn(alignment.turn_deg - northDeg);
}

export function withShownTurn(alignment: Alignment, shownDeg: number, northDeg: number): Alignment {
  return { ...alignment, turn_deg: normalisedTurn(shownDeg + northDeg) };
}

export function widthMetres(alignment: Alignment, size: ImageSize): number {
  return size.width * alignment.metres_per_pixel;
}

export function withWidthMetres(alignment: Alignment, size: ImageSize, widthMetresValue: number): Alignment {
  return { ...alignment, metres_per_pixel: widthMetresValue / size.width };
}

/** A pixel's offset from the image centre in the model plan. */
function offsetFromCentre(metresPerPixel: number, turnDeg: number, size: ImageSize, pixel: PixelPoint): PlanPoint {
  const along = (pixel[0] - size.width / 2) * metresPerPixel;     // a, along the image's right
  const up = (size.height / 2 - pixel[1]) * metresPerPixel;       // b, along the image's up
  const sin = Math.sin(turnDeg * DEGREES), cos = Math.cos(turnDeg * DEGREES);
  return [along * cos + up * sin, -along * sin + up * cos];
}

export function pixelToModel(alignment: Alignment, size: ImageSize, pixel: PixelPoint): PlanPoint {
  const [dx, dy] = offsetFromCentre(alignment.metres_per_pixel, alignment.turn_deg, size, pixel);
  return [alignment.centre_x + dx, alignment.centre_y + dy];
}

export function modelToPixel(alignment: Alignment, size: ImageSize, point: PlanPoint): PixelPoint {
  const dx = point[0] - alignment.centre_x, dy = point[1] - alignment.centre_y;
  const sin = Math.sin(alignment.turn_deg * DEGREES), cos = Math.cos(alignment.turn_deg * DEGREES);
  const along = dx * cos - dy * sin;
  const up = dx * sin + dy * cos;
  return [size.width / 2 + along / alignment.metres_per_pixel, size.height / 2 - up / alignment.metres_per_pixel];
}

/** The image placed so that `pixel` lies on `point`, with the given scale and turn. */
function placedWith(metresPerPixel: number, turnDeg: number, size: ImageSize, pixel: PixelPoint, point: PlanPoint): Alignment {
  const [dx, dy] = offsetFromCentre(metresPerPixel, turnDeg, size, pixel);
  return { centre_x: point[0] - dx, centre_y: point[1] - dy, metres_per_pixel: metresPerPixel, turn_deg: turnDeg };
}

export function movedTo(alignment: Alignment, size: ImageSize, pixel: PixelPoint, point: PlanPoint): Alignment {
  return placedWith(alignment.metres_per_pixel, alignment.turn_deg, size, pixel, point);
}

/** Bearing in degrees clockwise from +Y of the vector (x, y). */
function bearingOf(x: number, y: number): number {
  return Math.atan2(x, y) / DEGREES;
}

/** The bearing, clockwise from the image's up, of the line between two pixels (v points down, so it is turned up). */
function pixelLineBearing(pixels: [PixelPoint, PixelPoint]): number {
  return bearingOf(pixels[1][0] - pixels[0][0], -(pixels[1][1] - pixels[0][1]));
}

const pixelDistance = (pixels: [PixelPoint, PixelPoint]) => Math.hypot(pixels[1][0] - pixels[0][0], pixels[1][1] - pixels[0][1]);
const modelDistance = (points: [PlanPoint, PlanPoint]) => Math.hypot(points[1][0] - points[0][0], points[1][1] - points[0][1]);

export function twoPointMatch(size: ImageSize, pixels: [PixelPoint, PixelPoint], points: [PlanPoint, PlanPoint]): Alignment | Refusal {
  const onImage = pixelDistance(pixels), inModel = modelDistance(points);
  if (onImage < TOO_CLOSE_PIXELS) return PIXELS_TOO_CLOSE;
  if (inModel < TOO_CLOSE_METRES) return POINTS_TOO_CLOSE;
  const modelBearing = bearingOf(points[1][0] - points[0][0], points[1][1] - points[0][1]);
  const turn = normalisedTurn(modelBearing - pixelLineBearing(pixels));
  return placedWith(inModel / onImage, turn, size, pixels[0], points[0]);
}

/** Rescales so the line between the two pixels is `lengthMetres` long; the first pixel stays where it is in the model. */
export function scaledAbout(alignment: Alignment, size: ImageSize, pixels: [PixelPoint, PixelPoint], lengthMetres: number): Alignment | Refusal {
  const onImage = pixelDistance(pixels);
  if (onImage < TOO_CLOSE_PIXELS) return PIXELS_TOO_CLOSE;
  if (!Number.isFinite(lengthMetres) || lengthMetres <= 0) return LENGTH_NOT_POSITIVE;
  const kept = pixelToModel(alignment, size, pixels[0]);
  return placedWith(lengthMetres / onImage, alignment.turn_deg, size, pixels[0], kept);
}

/** Turns so the line between the two pixels points along `bearingDeg` from true north; the first pixel stays put. */
export function turnedToBearing(alignment: Alignment, size: ImageSize, pixels: [PixelPoint, PixelPoint], bearingDeg: number, northDeg: number): Alignment | Refusal {
  if (pixelDistance(pixels) < TOO_CLOSE_PIXELS) return PIXELS_TOO_CLOSE;
  const turn = normalisedTurn(bearingDeg + northDeg - pixelLineBearing(pixels));
  const kept = pixelToModel(alignment, size, pixels[0]);
  return placedWith(alignment.metres_per_pixel, turn, size, pixels[0], kept);
}

/** Turns so the line between the two pixels runs along the line between the two model points; the first pixel stays put. */
export function turnedToLine(alignment: Alignment, size: ImageSize, pixels: [PixelPoint, PixelPoint], points: [PlanPoint, PlanPoint]): Alignment | Refusal {
  if (pixelDistance(pixels) < TOO_CLOSE_PIXELS) return PIXELS_TOO_CLOSE;
  if (modelDistance(points) < TOO_CLOSE_METRES) return POINTS_TOO_CLOSE;
  const modelBearing = bearingOf(points[1][0] - points[0][0], points[1][1] - points[0][1]);
  const turn = normalisedTurn(modelBearing - pixelLineBearing(pixels));
  const kept = pixelToModel(alignment, size, pixels[0]);
  return placedWith(alignment.metres_per_pixel, turn, size, pixels[0], kept);
}

/** The first placement: centred on the model's bounds (or the origin), 3 times the longest side wide, top to north. */
export function startingAlignment(size: ImageSize, planBounds: [PlanPoint, PlanPoint] | null, northDeg: number): Alignment {
  const centre: PlanPoint = planBounds
    ? [(planBounds[0][0] + planBounds[1][0]) / 2, (planBounds[0][1] + planBounds[1][1]) / 2]
    : [0, 0];
  const longest = planBounds
    ? Math.max(planBounds[1][0] - planBounds[0][0], planBounds[1][1] - planBounds[0][1])
    : 0;
  const side = longest > 0 ? longest : START_LONGEST_SIDE_WITHOUT_MODEL;
  return {
    centre_x: centre[0], centre_y: centre[1],
    metres_per_pixel: (START_WIDTH_PER_LONGEST_SIDE * side) / size.width,
    turn_deg: northDeg,
  };
}

/** The number in typed text, ignoring spaces of any kind (digit groups, no-break spaces) and taking a comma as the decimal point; NaN for text that is not one. */
export function typedNumber(text: string): number {
  const compact = text.replace(/\s/g, "").replace(",", ".");
  return compact === "" ? Number.NaN : Number(compact);
}
