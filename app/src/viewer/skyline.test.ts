import * as THREE from "three";
import { expect, test } from "vitest";
import type { Point3 } from "./local_origin";
import { eyeIsEnclosed, eyeOf, lookupDirection, skylineScene, SKYLINE_CONTEXT, SKYLINE_OUTLINE } from "./skyline";

const expectPoint = (actual: Point3, expected: Point3) => actual.forEach((value, index) => expect(value).toBeCloseTo(expected[index], 9));

test("the eye stands in the middle of the maximum volume in plan, at half its height by default or at the height given above its base", () => {
  const bounds: [Point3, Point3] = [[0, 0, 5], [40, 20, 35]];
  expect(eyeOf(bounds, null)).toEqual([20, 10, 20]);
  expect(eyeOf(bounds, 3)).toEqual([20, 10, 8]);
  expect(eyeOf(bounds, 0)).toEqual([20, 10, 5]);
  expect(eyeOf(bounds, 50)).toEqual([20, 10, 35]);           // a height kept from a taller maximum volume stays inside this one
});

test("the cube map is read in the model's frame: bearing 0 is model +Y, bearing 90 model +X, altitude 90 up, and North turns the bearings", () => {
  expectPoint(lookupDirection(0, 0, 0), [0, 1, 0]);
  expectPoint(lookupDirection(90, 0, 0), [1, 0, 0]);
  expectPoint(lookupDirection(0, 90, 0), [0, 0, 1]);
  expectPoint(lookupDirection(0, 0, 90), [1, 0, 0]);
  expectPoint(lookupDirection(180, -30, 0), [0, -Math.cos(Math.PI / 6), -0.5]);
});

test("the skyline's scene draws the meshes of the surroundings in one channel and the lines of the maximum volume in another, and nothing else", () => {
  const box = new THREE.BoxGeometry(1, 1, 1);
  const context = new THREE.Group();
  context.name = "context";
  context.add(new THREE.Mesh(box, new THREE.MeshLambertMaterial()), new THREE.LineSegments(new THREE.EdgesGeometry(box), new THREE.LineBasicMaterial()));
  context.position.set(10, 0, 0);
  const terrain = new THREE.Mesh(box, new THREE.MeshLambertMaterial());
  terrain.name = "terrain";
  const maxVolume = new THREE.Group();
  maxVolume.name = "max_volume";
  maxVolume.add(new THREE.LineSegments(new THREE.EdgesGeometry(box), new THREE.LineBasicMaterial()));

  const scene = skylineScene([context, terrain, maxVolume]);
  const drawn = scene.children as (THREE.Mesh | THREE.LineSegments)[];
  const colours = drawn.map((object) => `${object.type}:${(object.material as THREE.MeshBasicMaterial).color.getHexString()}`);
  expect(colours).toEqual([`Mesh:${SKYLINE_CONTEXT.getHexString()}`, `Mesh:${SKYLINE_CONTEXT.getHexString()}`, `LineSegments:${SKYLINE_OUTLINE.getHexString()}`]);
  expect(drawn[0].geometry).toBe(box);                       // the layers' geometry is drawn as it is, not copied
  expect(new THREE.Vector3().setFromMatrixPosition(drawn[0].matrixWorld).x).toBe(10);      // where the layer stands
});

test("the eye is inside a building when the context closes it in within 30 m on all six sides, not in the open or beside one", () => {
  const building = (size: number, at: Point3) => {
    const group = new THREE.Group();
    group.name = "context";
    group.add(new THREE.Mesh(new THREE.BoxGeometry(size, size, size).translate(...at), new THREE.MeshLambertMaterial({ side: THREE.DoubleSide })));
    return group;
  };
  expect(eyeIsEnclosed(building(20, [0, 0, 0]), [0, 0, 0])).toBe(true);
  expect(eyeIsEnclosed(building(80, [0, 0, 0]), [0, 0, 0])).toBe(false);          // its walls are 40 m away
  expect(eyeIsEnclosed(building(20, [30, 0, 0]), [0, 0, 0])).toBe(false);         // beside it: one side only
  expect(eyeIsEnclosed(null, [0, 0, 0])).toBe(false);
});
