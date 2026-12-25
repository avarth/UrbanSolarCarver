// @vitest-environment node
import { afterEach, expect, test, vi } from "vitest";
import { messages } from "../messages";
import { isObjText, loadMesh, MeshNotReadableError } from "./loaders";

afterEach(() => {
  vi.unstubAllGlobals();
});

function answerWith(body: BodyInit) {
  const fetchStub = vi.fn(async (_address: string, _options?: RequestInit) => new Response(body));
  vi.stubGlobal("fetch", fetchStub);
  return fetchStub;
}

const ORIGIN: [number, number, number] = [500000.25, 4200000.5, 10];

function firstVertex(positions: ArrayLike<number>): number[] {
  return [positions[0], positions[1], positions[2]];
}

test("a mesh is fetched with the token header", async () => {
  const fetchStub = answerWith("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n");
  await loadMesh("/api/projects/p/run/files/envelope.obj", "secret", "obj");
  const [address, options] = fetchStub.mock.calls[0];
  expect(address).toBe("/api/projects/p/run/files/envelope.obj");
  expect(new Headers(options!.headers).get("X-USC-Token")).toBe("secret");
});

test("OBJ coordinates are shifted to the local origin before they become float32", async () => {
  answerWith("v 500012.345 4200007.891 12.5\nv 500013.345 4200007.891 12.5\nv 500012.345 4200008.891 12.5\nf 1 2 3\n");
  const geometry = await loadMesh("/m.obj", "t", "obj", ORIGIN);
  const [x, y, z] = firstVertex(geometry.getAttribute("position").array);
  expect(x).toBeCloseTo(12.095, 3); expect(y).toBeCloseTo(7.391, 3); expect(z).toBeCloseTo(2.5, 3);
});

test("ASCII PLY coordinates are shifted before they become float32, whatever the other vertex properties", async () => {
  const ply = ["ply", "format ascii 1.0", "comment exported", "element vertex 3", "property float nx", "property float x", "property float y",
               "property float z", "property uchar red", "element face 1", "property list uchar uint vertex_indices", "end_header",
               "0 500012.345 4200007.891 12.5 250", "0 500013.345 4200007.891 12.5 250", "0 500012.345 4200008.891 12.5 250", "3 0 1 2", ""].join("\n");
  answerWith(ply);
  const geometry = await loadMesh("/m.ply", "t", "ply", ORIGIN);
  const [x, y, z] = firstVertex(geometry.getAttribute("position").array);
  expect(x).toBeCloseTo(12.095, 3); expect(y).toBeCloseTo(7.391, 3); expect(z).toBeCloseTo(2.5, 3);
});

test("ASCII STL coordinates are shifted before they become float32", async () => {
  const stl = ["solid s", "facet normal 0 0 1", "outer loop", "vertex 500012.345 4200007.891 12.5", "vertex 500013.345 4200007.891 12.5",
               "vertex 500012.345 4200008.891 12.5", "endloop", "endfacet", "endsolid s", ""].join("\n");
  answerWith(stl);
  const geometry = await loadMesh("/m.stl", "t", "stl", ORIGIN);
  const [x, y] = firstVertex(geometry.getAttribute("position").array);
  expect(x).toBeCloseTo(12.095, 3); expect(y).toBeCloseTo(7.391, 3);
});

test("a binary mesh is shifted after parsing", async () => {
  const triangleCount = 1;
  const buffer = new ArrayBuffer(84 + 50 * triangleCount);
  const view = new DataView(buffer);
  view.setUint32(80, triangleCount, true);
  const corners = [[110, 20, 30], [111, 20, 30], [110, 21, 30]];
  corners.forEach((corner, cornerIndex) => corner.forEach((value, axis) => view.setFloat32(84 + 12 + cornerIndex * 12 + axis * 4, value, true)));
  answerWith(buffer);
  const geometry = await loadMesh("/m.stl", "t", "stl", [100, 20, 25]);
  expect(firstVertex(geometry.getAttribute("position").array)).toEqual([10, 0, 5]);
});

test("an empty OBJ gives an empty geometry", async () => {
  answerWith("");
  const geometry = await loadMesh("/plates.obj", "t", "obj");
  expect(geometry.getAttribute("position").count).toBe(0);
  expect(geometry.userData.partNames).toEqual([]);
});

test("the parts of an OBJ stay apart as groups with their names", async () => {
  answerWith(["o floor_0_plate_0", "v 0 0 0", "v 1 0 0", "v 0 1 0", "f 1 2 3",
              "o floor_1_plate_0", "v 0 0 3", "v 1 0 3", "v 0 1 3", "f 4 5 6", ""].join("\n"));
  const geometry = await loadMesh("/plates.obj", "t", "obj");
  expect(geometry.groups).toHaveLength(2);
  expect(geometry.userData.partNames).toEqual(["floor_0_plate_0", "floor_1_plate_0"]);
});

test("a file the loaders cannot parse (a truncated ASCII PLY) rejects with MeshNotReadableError and the reason of messages.ts", async () => {
  const twoVertexLinesMissing = ["ply", "format ascii 1.0", "element vertex 3", "property float x", "property float y", "property float z",
                                 "element face 1", "property list uchar uint vertex_indices", "end_header", "0 0 0", ""].join("\n");
  answerWith(twoVertexLinesMissing);
  const loading = loadMesh("/broken.ply", "t", "ply", ORIGIN);
  await expect(loading).rejects.toBeInstanceOf(MeshNotReadableError);
  await expect(loading).rejects.toThrow(messages.meshCannotBeDrawn);
});

test("a mesh of a type the view does not draw rejects with the reason of messages.ts", async () => {
  answerWith("not a mesh");
  const loading = loadMesh("/m.3dm", "t", "3dm");
  await expect(loading).rejects.toBeInstanceOf(MeshNotReadableError);
  await expect(loading).rejects.toThrow(messages.meshTypeCannotBeShown("3dm"));
});

test("an OBJ has OBJ lines, or none: a text file is not one, while a file of nothing is a mesh of nothing", () => {
  expect(isObjText("# exported\nv 0 0 0\nf 1 1 1\n")).toBe(true);
  expect(isObjText("\n# nothing kept\n")).toBe(true);
  expect(isObjText("")).toBe(true);
  expect(isObjText("This is not a mesh.\nv 0 0 0")).toBe(false);
});


test("a binary PLY of double coordinates (a set picked or drawn in the app) is shifted while double, then drawn as float32", async () => {
  const header = ["ply", "format binary_little_endian 1.0", "element vertex 3", "property double x", "property double y", "property double z",
                  "property float nx", "property float ny", "property float nz", "element face 1", "property list uchar int vertex_indices",
                  "end_header", ""].join("\n");
  const headerBytes = new TextEncoder().encode(header);
  const vertexBytes = 3 * (3 * 8 + 3 * 4);
  const buffer = new ArrayBuffer(headerBytes.length + vertexBytes + 1 + 3 * 4);
  new Uint8Array(buffer).set(headerBytes);
  const view = new DataView(buffer);
  let at = headerBytes.length;
  for (const [x, y, z] of [[500012.345, 4200007.891, 12.5], [500013.345, 4200007.891, 12.5], [500012.345, 4200008.891, 12.5]]) {
    for (const value of [x, y, z]) { view.setFloat64(at, value, true); at += 8; }
    for (const value of [0, 0, 1]) { view.setFloat32(at, value, true); at += 4; }
  }
  view.setUint8(at, 3); at += 1;
  [0, 1, 2].forEach((corner) => { view.setInt32(at, corner, true); at += 4; });
  answerWith(buffer);
  const geometry = await loadMesh("/ground_1.ply", "t", "ply", ORIGIN);
  const positions = geometry.getAttribute("position").array;
  expect(positions).toBeInstanceOf(Float32Array);                  // WebGL draws no Float64Array: every frame would throw
  const [x, y, z] = firstVertex(positions);
  expect(x).toBeCloseTo(12.095, 3); expect(y).toBeCloseTo(7.391, 3); expect(z).toBeCloseTo(2.5, 3);
});

/** A GLB 2.0 of one triangle at the given glTF coordinates: one mesh, one node, a float32 POSITION accessor, no indices. */
function oneTriangleGlb(corners: number[][]): ArrayBuffer {
  const positions = new Float32Array(corners.flat());
  const axis = (pick: (a: number, b: number) => number) => [0, 1, 2].map((i) => corners.map((c) => c[i]).reduce(pick));
  const json = JSON.stringify({
    asset: { version: "2.0" }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: "VEC3", min: axis(Math.min), max: axis(Math.max) }],
    bufferViews: [{ buffer: 0, byteLength: positions.byteLength }], buffers: [{ byteLength: positions.byteLength }],
  });
  const jsonBytes = new TextEncoder().encode(json.padEnd(Math.ceil(json.length / 4) * 4, " "));
  const binLength = Math.ceil(positions.byteLength / 4) * 4;
  const glb = new ArrayBuffer(12 + 8 + jsonBytes.length + 8 + binLength);
  const view = new DataView(glb);
  view.setUint32(0, 0x46546c67, true); view.setUint32(4, 2, true); view.setUint32(8, glb.byteLength, true);
  view.setUint32(12, jsonBytes.length, true); view.setUint32(16, 0x4e4f534a, true);
  new Uint8Array(glb, 20, jsonBytes.length).set(jsonBytes);
  const binStart = 20 + jsonBytes.length;
  view.setUint32(binStart, binLength, true); view.setUint32(binStart + 4, 0x004e4942, true);
  new Uint8Array(glb, binStart + 8, positions.byteLength).set(new Uint8Array(positions.buffer));
  return glb;
}

test("a GLB is Y-up: its corners are turned to Z-up before the shift to the local origin", async () => {
  answerWith(oneTriangleGlb([[110, 30, -20], [111, 30, -20], [110, 31, -20]]));    // glTF coordinates
  const geometry = await loadMesh("/m.glb", "t", "glb", [100, 20, 25]);
  expect(firstVertex(geometry.getAttribute("position").array)).toEqual([10, 0, 5]);   // USC (110, 20, 30)
});
