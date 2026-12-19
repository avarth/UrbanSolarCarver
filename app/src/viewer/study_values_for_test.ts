// Packed study values for tests, as local_web_service/simulation.study_values packs them: shared by the decoder's test and the
// workspace's (the fake service answers GET studies/{id}/values with one).

/** uint32 header length; the header as JSON padded with spaces to a multiple of 4; float32 the quads, then each column. */
export function packedStudyValues(header: object, quads: number[], columns: number[][]): ArrayBuffer {
  let headerText = JSON.stringify(header);
  headerText += " ".repeat((4 - (headerText.length % 4)) % 4);
  const headerBytes = new TextEncoder().encode(headerText);
  const floats = [...quads, ...columns.flat()];
  const buffer = new ArrayBuffer(4 + headerBytes.length + floats.length * 4);
  new DataView(buffer).setUint32(0, headerBytes.length, true);
  new Uint8Array(buffer, 4, headerBytes.length).set(headerBytes);
  new Float32Array(buffer, 4 + headerBytes.length).set(floats);
  return buffer;
}

/** One unit square patch per point along x, at height 0 in a frame at the origin, facing up, with *columns* by name (each one value
 * per point); the last *geometryPointCount* points are on the faces of the study's geometry. */
export function studyValuesOf(columns: Record<string, number[]>, unit = "h", geometryPointCount = 0, geometry?: string, sunDayStep = 1,
                              pointsKey?: string, withQuads = true, extraHeader: object = {}): ArrayBuffer {
  const names = Object.keys(columns);
  const count = columns[names[0]].length;
  const quads = Array.from({ length: count }, (_, point) => [point, 0, 0, point + 1, 0, 0, point + 1, 1, 0, point, 1, 0]).flat();
  // The result's geometry: the column after "open", "none" with only "open" (as the service names it).
  const stand = geometry ?? names.find((name) => name !== "open") ?? "none";
  const keyed = pointsKey === undefined ? {} : { points_key: pointsKey, quads: withQuads };
  return packedStudyValues({ frame: [0, 0, 0], point_count: count, columns: names, unit, geometry_point_count: geometryPointCount, geometry: stand,
                             sun_day_step: sunDayStep, ...keyed, ...extraHeader }, withQuads ? quads : [], names.map((name) => columns[name]));
}

/** The values of a view study, as studyValuesOf makes them, with *header* (view_from, features): those from the surface are *columns*, those of a
 * standing person *standing* (the same when absent); for each point its left-out mark and whether it is steep (0 and level when absent). */
export function viewStudyValuesOf(columns: Record<string, number[]>, header: object, marks: { leftOut?: number[]; steep?: number[]; standing?: Record<string, number[]> } = {}): ArrayBuffer {
  const count = Object.values(columns)[0].length, none = new Array<number>(count).fill(0);
  const packed = new Uint8Array(studyValuesOf(columns, "%", 0, undefined, 1, undefined, true, { ...header, left_out: true, standing: true }));
  const eyes = new Uint8Array(Float32Array.from(Object.keys(columns).flatMap((name) => (marks.standing ?? columns)[name])).buffer);
  return Uint8Array.from([...packed, ...eyes, ...(marks.leftOut ?? none), ...(marks.steep ?? none)]).buffer;
}
