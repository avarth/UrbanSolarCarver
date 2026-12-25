// @vitest-environment node
import * as THREE from "three";
import { expect, test } from "vitest";
import type { Point3 } from "./local_origin";
import { defaultEyeHeightM, eyeIsEnclosed, eyeOf, lookupDirection, skylineScene, SKYLINE_CONTEXT, SKYLINE_OUTLINE } from "./skyline";

const expectPoint = (actual: Point3, expected: Point3) => actual.forEach((value, index) => expect(value).toBeCloseTo(expected[index], 9));

test("the eye stands above the scene hemisphere's centre, the middle of the site, at the height given above the maximum volume's base", () => {
  const bounds: [Point3, Point3] = [[0, 0, 5], [40, 20, 35]];
  const sphere = { centre: [30, 4, 5] as Point3, radius: 60 };           // the test surfaces to one side: not the volume's middle
  expect(eyeOf(sphere, bounds, 3)).toEqual([30, 4, 8]);
  expect(eyeOf(sphere, bounds, 0)).toEqual([30, 4, 5]);
  expect(eyeOf(sphere, bounds, 50)).toEqual([30, 4, 35]);    // a height kept from a taller maximum volume stays inside this one
});

test("the default eye height is the middle height of the test surfaces, from 1.5 m to the top, raised 3 m at a time while the eye is in a building", () => {
  const volume: [Point3, Point3] = [[0, 0, 0], [10, 10, 40]];
  const open = () => false;
  expect(defaultEyeHeightM(volume, [[0, 0, 6], [10, 0.1, 18]], open)).toBe(12);
  expect(defaultEyeHeightM(volume, null, open)).toBe(20);                                  // without test surfaces: half the height
  expect(defaultEyeHeightM(volume, [[0, 0, 6], [10, 0.1, 18]], (height) => height < 20)).toBe(21);
  expect(defaultEyeHeightM(volume, [[0, 0, 0], [10, 0.1, 2]], open)).toBe(1.5);
  expect(defaultEyeHeightM(volume, [[0, 0, 6], [10, 0.1, 18]], () => true)).toBe(40);     // the top, however high the building
  expect(defaultEyeHeightM([[0, 0, 5], [10, 10, 45]], [[0, 0, 11], [10, 0.1, 23]], open)).toBe(12);       // above the base of the maximum volume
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

test("the eye is inside a building under a roof with walls on all four sides, however far, not in a street, under a roof open on one side or in the open", () => {
  const context = (...boxes: [Point3, Point3][]) => {
    const group = new THREE.Group();
    group.name = "context";
    for (const [min, max] of boxes) {
      const geometry = new THREE.BoxGeometry(max[0] - min[0], max[1] - min[1], max[2] - min[2]).translate((min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2);
      group.add(new THREE.Mesh(geometry, new THREE.MeshLambertMaterial({ side: THREE.DoubleSide })));
    }
    return group;
  };
  const eye: Point3 = [0, 0, 10];
  expect(eyeIsEnclosed(context([[-50, -50, 0], [50, 50, 40]]), eye)).toBe(true);                     // a building 100 by 100 by 40 m round the eye
  expect(eyeIsEnclosed(context([[-40, -500, 0], [-10, 500, 30]], [[10, -500, 0], [40, 500, 30]]), eye)).toBe(false);     // a street, sky above
  const roof: [Point3, Point3] = [[-20, -20, 20], [20, 20, 21]];
  const walls: [Point3, Point3][] = [[[-21, -20, 0], [-20, 20, 20]], [[20, -20, 0], [21, 20, 20]], [[-20, 20, 0], [20, 21, 20]]];
  expect(eyeIsEnclosed(context(roof, ...walls), eye)).toBe(false);                                     // open to the south
  expect(eyeIsEnclosed(context(roof, ...walls, [[-20, -21, 0], [20, -20, 20]]), eye)).toBe(true);      // and closed: no floor needed
  expect(eyeIsEnclosed(context([[100, 100, 0], [120, 120, 30]]), eye)).toBe(false);                  // in the open
  expect(eyeIsEnclosed(null, eye)).toBe(false);
});

test("a closed building counts whatever the material of its meshes, and as bare geometry, though from inside every face is seen from the back", () => {
  const building = new THREE.BoxGeometry(100, 100, 40).translate(0, 0, 20);          // outward normals
  const eye: Point3 = [0, 0, 10];
  expect(eyeIsEnclosed(new THREE.Mesh(building, new THREE.MeshBasicMaterial({ side: THREE.FrontSide })), eye)).toBe(true);
  const moved = new THREE.Group();
  moved.position.set(1000, 0, 0);
  moved.add(new THREE.Mesh(building));
  expect(eyeIsEnclosed(moved, eye)).toBe(false);                                       // where the mesh stands, not where its geometry is
  expect(eyeIsEnclosed(moved, [1000, 0, 10])).toBe(true);
  expect(eyeIsEnclosed(building, eye)).toBe(true);
  expect(eyeIsEnclosed(building, [0, 0, 50])).toBe(false);                             // above its roof
});
