// The 3D pictures of the project report. A second 3D view, outside the window, draws the same layers the workspaces draw, on white and
// from the
// app's first view direction or the view the user chose, and gives each picture as a JPEG data address, so the view on screen does not move. It is
// open only while a report is written.
import * as THREE from "three";
import type { CriterionCarvingSummary } from "../api_client/client";
import { carvedVoxelsByCriterion, type CarvedByCriterion } from "../viewer/carved_by_criterion_decoder";
import { colourToken } from "../viewer/colour_scales";
import { valuePaletteOf } from "../viewer/study_palettes";
import {
  buildingMassingLayer, carvedByCriterionLayer, contextLayer, envelopeLayer, keptVoxelColouring, keptVoxelsLayer, massingOutsideLayer, massingReceivedLayer,
  massingRoomLayer, baseVolumeLayer, maxVolumeLayer, splitScorePoints, studyValuesLayer, terrainLayer, testSurfacesLayer, viewBandLayer, type BandFeature, type LayerName,
} from "../viewer/layers";
import { northDirection } from "../viewer/compass";
import { layerHooks } from "../viewer/layer_hooks";
import type { Point3 } from "../viewer/local_origin";
import { ViewerScene, type CameraView } from "../viewer/scene";
import { voxelCentres, type ScorePoints } from "../viewer/score_points_decoder";
import type { Hemisphere } from "../viewer/sky_dome";
import { viewBandOnRing, type ViewBand } from "../viewer/view_band";
import { columnOf, type StudyStand } from "../viewer/study_values";
import { PICTURE_HEIGHT, PICTURE_WIDTH } from "./report_html";
import { patchCorners, type StudyValues } from "../viewer/study_values_decoder";

/** The geometry the pictures draw, as the workspace holds it; each null when the project has none. */
export interface ReportGeometry {
  origin: Point3;
  northDegrees: number;
  hemisphere: Hemisphere | null;
  maxVolume: THREE.BufferGeometry | null;
  baseVolume: THREE.BufferGeometry | null;
  testSurfaces: THREE.BufferGeometry | null;
  /** Each test surface set by its shown name. */
  testSurfaceSets: readonly { name: string; geometry: THREE.BufferGeometry }[];
  distantFeatures: readonly BandFeature[];
  context: THREE.BufferGeometry | null;
  terrain: THREE.BufferGeometry | null;
  envelope: THREE.BufferGeometry | null;
  massing: THREE.BufferGeometry | null;
  massingRoom: THREE.BufferGeometry | null;
  massingReceived: THREE.BufferGeometry | null;
  massingOutside: THREE.BufferGeometry | null;
  carvedByCriterion: CarvedByCriterion | null;
  /** The view every picture is taken from, in local coordinates; null: the app's first view, with each picture framed on what it shows. */
  view: CameraView | null;
}

/** The kept voxels of a criterion in the colours of their scores, and the range those run over (null: one colour, or heights). */
export interface KeptPicture {
  image: string;
  range: [number, number] | null;
}

export interface SurfaceSetPicture {
  name: string;
  areaM2: number;
  image: string;
}

/** What the report asks pictures of. A picture is null when there is nothing to draw in it. */
export interface ReportPainter {
  site: () => string | null;
  /** A picture of each test surface set alone, with its area in m². */
  testSurfaceSets: () => SurfaceSetPicture[];
  envelope: () => string | null;
  carvedByCriterion: (colours: ReadonlyMap<string, string>) => string | null;
  kept: (points: ScorePoints, carving: NonNullable<CriterionCarvingSummary["carving"]>) => KeptPicture | null;
  massing: () => string | null;
  study: (values: StudyValues, stand: StudyStand, range: [number, number]) => string | null;
  /** The furthest the project has come among its surroundings, for its tile on the start screen: the massing, else the envelope, else the sites. A
   *  morning sun lights it, from the north-east when the site is *southern*. */
  overview: (southern: boolean) => string | null;
  dispose: () => void;
}

// The view looks down at about 36 degrees, so a site is lower in the picture than its sphere: the sphere's radius is cut to this share
const SITE_FRAME_SHARE = 0.82;
// A tile's picture has some of the surroundings around the maximum volume: more around a tall one, less around wide and low ones, whose
// sphere is mostly empty
const TILE_FRAME_SHARE_LOW = 0.8;
const TILE_FRAME_SHARE_TALL = 1.2;
// The sun of a tile's picture: a morning one, 60 degrees off the noon side, low enough for shadows that show the heights
const TILE_SUN_FROM_NOON_DEGREES = 60;
const TILE_SUN_ALTITUDE_DEGREES = 38;
const TILE_SUN_INTENSITY = 4.2;
const TILE_SKY_INTENSITY = 2.3;

/** The area of a mesh's triangles, in m². */
function areaOf(mesh: THREE.BufferGeometry): number {
  const position = mesh.getAttribute("position"), index = mesh.getIndex();
  const triangle = new THREE.Triangle(), at = (corner: number) => (index === null ? corner : index.getX(corner));
  let area = 0;
  for (let corner = 0; corner + 2 < (index === null ? position.count : index.count); corner += 3) {
    triangle.setFromAttributeAndIndices(position, at(corner), at(corner + 1), at(corner + 2));
    area += triangle.getArea();
  }
  return area;
}

/** A painter over *geometry*; null where the browser draws no 3D. */
export function openReportPainter(geometry: ReportGeometry): ReportPainter | null {
  const container = document.createElement("div");
  container.setAttribute("aria-hidden", "true");
  container.style.cssText = `position:fixed;left:-${PICTURE_WIDTH * 2}px;top:0;width:${PICTURE_WIDTH}px;height:${PICTURE_HEIGHT}px;pointer-events:none;`;
  document.body.appendChild(container);
  let scene: ViewerScene;
  try {
    scene = new ViewerScene(container);
  } catch {
    container.remove();
    return null;
  }
  scene.setGroundAid("compass_ring");
  scene.setNorth(geometry.northDegrees);
  scene.setSceneHemisphere(geometry.hemisphere);

  // Every picture of the whole site has one frame, around the maximum volume and the test surfaces: a study's ground reaches farther
  const siteBox = new THREE.Box3();
  for (const mesh of [geometry.maxVolume, geometry.testSurfaces]) {
    if (mesh === null) continue;
    mesh.computeBoundingBox();
    siteBox.union(mesh.boundingBox!);
  }

  /** The features on their band, standing on the compass ring; null without a painted one. */
  const bandOfFeatures = (): { band: ViewBand; layer: THREE.Object3D } | null => {
    const features = geometry.distantFeatures.filter(({ squares }) => squares.length > 0);
    if (features.length === 0 || geometry.hemisphere === null) return null;
    const band = viewBandOnRing(geometry.hemisphere, features.flatMap(({ squares }) => squares));
    return { band, layer: viewBandLayer(features, band, geometry.northDegrees, { spotlight: false }) };
  };

  let drawn: LayerName[] = [];
  /** Draws *layers* alone, with the surroundings, and takes the picture: of the whole site, or close to what is built on it. */
  const take = (layers: Partial<Record<LayerName, THREE.Object3D | null>>, { wholeSite = false, envelopeSeeThrough = false, band = null as ViewBand | null } = {}): string => {
    for (const name of drawn) scene.setLayer(name, null);
    const all = { context: geometry.context && contextLayer(geometry.context.clone()), terrain: geometry.terrain && terrainLayer(geometry.terrain.clone()), ...layers };
    drawn = [];
    for (const [name, object] of Object.entries(all) as [LayerName, THREE.Object3D | null][]) {
      if (object === null) continue;
      scene.setLayer(name, object);
      scene.setLayerVisible(name, true);
      drawn.push(name);
    }
    scene.setEnvelopeSeeThrough(envelopeSeeThrough);
    if (geometry.view === null) scene.turnToFirstView();        // framing the band looks from lower down
    else scene.showView(geometry.view);
    if (band !== null) scene.frameBand(band);                   // from the side of the view
    else if (geometry.view !== null) return scene.picture();
    else if (wholeSite && !siteBox.isEmpty()) scene.frameBox(siteBox.min.toArray(), siteBox.max.toArray(), { instant: true, closer: SITE_FRAME_SHARE });
    else scene.frameAll(true);
    return scene.picture();
  };
  const maxVolume = (appearance: "solid" | "ghost") => geometry.maxVolume && maxVolumeLayer(geometry.maxVolume.clone(), appearance);
  const envelope = () => geometry.envelope && envelopeLayer(geometry.envelope.clone());
  const massing = () => geometry.massing && buildingMassingLayer(geometry.massing.clone());
  const massingReceived = () => geometry.massingReceived && massingReceivedLayer(geometry.massingReceived.clone());

  const surfaces = (set: THREE.BufferGeometry) => testSurfacesLayer([{ name: "plain", colour: null, geometry: set.clone(), labels: [] }]);

  return {
    site: () => {
      if (geometry.maxVolume === null) return null;
      const features = bandOfFeatures();
      return take({ max_volume: maxVolume("solid"), test_surfaces: geometry.testSurfaces && surfaces(geometry.testSurfaces), view_features: features?.layer ?? null },
                  { wholeSite: true, band: features?.band ?? null });
    },
    testSurfaceSets: () => geometry.testSurfaceSets.map(({ name, geometry: set }) => ({
      name, areaM2: areaOf(set), image: take({ max_volume: maxVolume("ghost"), test_surfaces: surfaces(set) }, { wholeSite: true }) })),
    envelope: () => (geometry.envelope === null ? null : take({ max_volume: maxVolume("ghost"), envelope: envelope() })),
    carvedByCriterion: (colours) => {
      const carved = geometry.carvedByCriterion;
      if (carved === null) return null;
      return take({ max_volume: maxVolume("ghost"), carved_by_criterion: carvedByCriterionLayer({
        voxels: carvedVoxelsByCriterion(carved, geometry.origin), colours: carved.criterionIds.map((id) => colours.get(id) ?? colourToken("carved")), voxelSize: carved.voxelSize }) });
    },
    kept: (points, carving) => {
      if (points.kept === null) return null;
      const heights = carving.view?.curve?.against === "height_m" || carving.view?.counted != null;
      const colouring = keptVoxelColouring(points, carving.threshold_value, heights ? carving.view?.counted?.from_m ?? carving.threshold_value : null);
      const { kept } = splitScorePoints(points, voxelCentres(points.header, points.indices, geometry.origin), colouring.values);
      if (kept.scores.length === 0) return null;
      return { range: colouring.range, image: take({ max_volume: maxVolume("ghost"), kept_voxels: keptVoxelsLayer({
        voxels: kept, voxelSize: points.header.voxel_size, colourRange: colouring.range, voxelCount: carving.voxels_kept }) }) };
    },
    massing: () => (geometry.massing === null ? null : take({
      building_massing: massing(),
      massing_room: geometry.massingRoom && massingRoomLayer(geometry.massingRoom.clone()),
      massing_received: massingReceived(),
      massing_outside: geometry.massingOutside && massingOutsideLayer(geometry.massingOutside.clone()),
    })),
    study: (values, stand, range) => {
      const column = columnOf(stand);
      if (values.values[column] === undefined || values.header.point_count === 0) return null;
      const patches = studyValuesLayer(patchCorners(values, geometry.origin));
      layerHooks(patches).recolour?.({ values, column, colourBy: "value", range, palette: valuePaletteOf(values.header.view_from), unit: values.header.unit, dimmed: false });
      return take({
        max_volume: stand === "none" || stand === "max_volume" ? maxVolume(stand === "none" ? "ghost" : "solid") : null,
        base_volume: stand === "base_volume" ? geometry.baseVolume && baseVolumeLayer(geometry.baseVolume.clone(), "solid") : null,
        envelope: stand === "envelope" ? envelope() : null,
        building_massing: stand === "massing" ? massing() : null,
        massing_received: stand === "massing" ? massingReceived() : null,
        study_values: patches,
      }, { wholeSite: true, envelopeSeeThrough: stand === "envelope" });
    },
    overview: (southern) => {
      const built = geometry.massing !== null ? { building_massing: massing(), massing_received: massingReceived() }
        : geometry.envelope !== null ? { max_volume: maxVolume("ghost"), envelope: envelope() }
          : { max_volume: maxVolume("solid"), test_surfaces: geometry.testSurfaces && surfaces(geometry.testSurfaces) };
      if (geometry.massing === null && geometry.envelope === null && geometry.maxVolume === null && geometry.context === null && geometry.terrain === null) return null;
      scene.setGroundAid("off");       // a ring with its bearings cannot be read at the size of a tile
      take(built, { wholeSite: true });
      if (geometry.view === null && geometry.maxVolume !== null) {      // nearer than the report's: around the volume alone, as test surfaces may reach far
        geometry.maxVolume.computeBoundingBox();
        const { min, max } = geometry.maxVolume.boundingBox!;
        const tallness = Math.min(1, (max.z - min.z) / Math.max(max.x - min.x, max.y - min.y));
        scene.frameBox(min.toArray(), max.toArray(), { instant: true, closer: THREE.MathUtils.lerp(TILE_FRAME_SHARE_LOW, TILE_FRAME_SHARE_TALL, tallness) });
      }
      const altitude = THREE.MathUtils.degToRad(TILE_SUN_ALTITUDE_DEGREES);
      const [east, north] = northDirection(geometry.northDegrees + (southern ? TILE_SUN_FROM_NOON_DEGREES : 180 - TILE_SUN_FROM_NOON_DEGREES));
      scene.setSunStudy([east * Math.cos(altitude), north * Math.cos(altitude), Math.sin(altitude)], true,
                        { sunColour: colourToken("light-morning"), sunIntensity: TILE_SUN_INTENSITY, skyIntensity: TILE_SKY_INTENSITY });
      const image = scene.picture(colourToken("picture-ground"));
      scene.setSunStudy(null, false);
      return image;
    },
    dispose: () => {
      scene.dispose();
      container.remove();
    },
  };
}
