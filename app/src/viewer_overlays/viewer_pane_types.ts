// The props of the 3D pane and the records they are made of.
//
// Coordinates are local: metres from the project's local origin, z up.
import type { ReactNode, Ref } from "react";
import type * as THREE from "three";
import type { RunSummary, SkippedSurfaces, SkyDome } from "../api_client/client";
import type { Alignment } from "../base_image/alignment";
import type { CarvedByCriterion } from "../viewer/carved_by_criterion_decoder";
import type { BandFeature, InspectLayerFile, MaxVolumeAppearance, ViewTargetPart, ViewTargetShade } from "../viewer/layers";
import type { Point3 } from "../viewer/local_origin";
import type { CameraView, LayerName, ViewerScene, ViewportTheme } from "../viewer/scene";
import type { ScorePoints } from "../viewer/score_points_decoder";
import type { Hemisphere } from "../viewer/sky_dome";
import type { StudyView } from "../viewer/study_values";
import type { SunPathWithNorth } from "../viewer/sun_path";
import type { SunStudyView } from "../viewer/sun_study";
import type { ViewBand } from "../viewer/view_band";

/** What the runs have produced. A field is null until its stage writes it. */
export interface ViewerResults {
  scorePoints: ScorePoints | null;
  carving: RunSummary["carving"];
  skyDome: SkyDome | null;
  /** Test surfaces the run left out. Null if it left none out. */
  skippedSurfaces: SkippedSurfaces | null;
  envelope: THREE.BufferGeometry | null;
  massing: THREE.BufferGeometry | null;
  /** Part of the form that FAR asks for and the envelope cuts off. */
  massingOutside?: THREE.BufferGeometry | null;
  /** Modules of the envelope that the form leaves unused. */
  massingRoom?: THREE.BufferGeometry | null;
  /** Floors received from sites that cannot reach their FAR. */
  massingReceived?: THREE.BufferGeometry | null;
  /**
   * Which criterion removed each voxel. Null with fewer than two criteria on,
   * and until every one of them has run.
   */
  carvedByCriterion: CarvedByCriterion | null;
}

export const NO_VIEWER_RESULTS: ViewerResults = { scorePoints: null, carving: null, skyDome: null, skippedSurfaces: null, envelope: null, massing: null, carvedByCriterion: null };

/** Name and colour of a criterion, for the voxels it removed. */
export interface CriterionSwatch {
  id: string;
  name: string;
  /** In the form "#RRGGBB". */
  colour: string;
}

/**
 * How the criterion in question uses a surface set. "plain" means that there is
 * no criterion in question.
 */
export type SetUse = "test_surface" | "view_target" | "unused" | "plain";

/** Row of a surface set in the layers menu. */
export interface SurfaceSetRow {
  file: string;
  /** Name that the app shows for the set. */
  name: string;
  use: SetUse;
  shown: boolean;
}

/** Surface set joined with others in one geometry. */
export interface JoinedFile {
  file: string;
  /** Number of triangles of the geometry that belong to the set. */
  triangles: number;
}

/** Surface set whose row the user points at. */
export interface PointedSet {
  file: string;
  geometry: THREE.BufferGeometry;
}

/** The project's surface sets, as the criterion in question uses them. */
export interface SurfaceSetsDrawing {
  /** Every set, in the project's order. */
  rows: SurfaceSetRow[];
  /** Criterion in question, or null. */
  criterion: { id: string; name: string; colour: string } | null;
  /** Shown test surfaces of the criterion, joined. */
  used: THREE.BufferGeometry | null;
  /** Shown sets that the criterion does not use, joined. */
  unused: THREE.BufferGeometry | null;
  /** Every shown set, joined, when there is no criterion in question. */
  plain: THREE.BufferGeometry | null;
  /** Shown view targets of the criterion, in the project's order. */
  targetFiles: string[];
  /** Sets behind each joined geometry, in joining order. A set without a mesh is left out. */
  joinedFiles: { used: JoinedFile[]; unused: JoinedFile[]; plain: JoinedFile[] };
}

/**
 * Targets of the shown Views criterion.
 *
 * They show and hide with the Surface sets row of the layers menu. That row
 * also offers the choice between the outlines and the shades.
 */
export interface ViewTargets {
  /** Outlines of the ticked targets, in the criterion's colour. */
  parts: ViewTargetPart[];
  /** Patches of each target with the share still seen. Absent without a carving. */
  shades?: ViewTargetShade[];
  /** The choice between outlines and shades is kept for each criterion. */
  criterionId: string;
}

/** What Inspect shows, and what the pane reports back to it. */
export interface InspectView {
  files: InspectLayerFile[];
  arrows: boolean;
  /** Called when the user clicks a surface of a file. */
  onSurfaceClick: (fileName: string, surface: number) => void;
  /** Box to bring into view. The camera moves only when `request` changes. */
  frame: { min: Point3; max: Point3; request: number } | null;
}

/** Painting of the distant features, while Inputs shows their section. */
export interface ViewPainting {
  /** Whether the context and the terrain are dimmed. */
  fade: boolean;
  /**
   * Return the element that draws the band and handles the pointer.
   *
   * `skylineSources` are the layers shown in the band's grey picture. `onBand`
   * takes the object for the pane's layer "view_features".
   */
  painter: (scene: ViewerScene, skylineSources: readonly (THREE.Object3D | null)[], onBand: (band: THREE.Object3D | null) => void) => ReactNode;
}

/** Return the view on screen for a picture with this width over height. */
export type PictureView = (aspect: number) => CameraView;

/**
 * Band of distant features round the model, the layer "view_features".
 *
 * The workspace decides which features it holds. The pane draws it whenever a
 * feature has squares.
 */
export interface ViewBandDrawing {
  features: BandFeature[];
  /** The project's other features, drawn fainter. */
  unpicked?: BandFeature[];
  band: ViewBand;
  /** Feature being edited, drawn stronger. */
  activeId?: number;
  /** Features of the criterion's run, for the choice "View remaining". */
  runFeatures?: BandFeature[];
  /**
   * Share of each square still seen, by "column,row". Null for a square that no
   * test point sees on an empty site.
   */
  shades?: Map<string, number | null>;
  /** The choice between features and "View remaining" is kept for each criterion. */
  criterionId?: string;
  /** Whether the layer stays hidden until the user shows it. */
  startsHidden?: boolean;
  /**
   * Whether `features` are those that block sun and sky. The pointer then says
   * that the fainter ones do not.
   */
  ofObstacles?: boolean;
}

export interface ViewerPaneProps {
  /** Receives the function that gives the view on screen. Null without a 3D view. */
  pictureViewRef?: Ref<PictureView>;

  // The inputs of the project.
  maxVolume: THREE.BufferGeometry | null;
  /** Part of the maximum volume below the base heights, drawn solid. */
  baseVolume?: THREE.BufferGeometry | null;
  maxVolumeAppearance: MaxVolumeAppearance;
  surfaceSets: SurfaceSetsDrawing;
  /** Called when the user ticks or unticks sets. The pane does not keep their state. */
  onSurfaceSetsShownChange?: (files: readonly string[], shown: boolean) => void;
  /** Set whose row the user points at, drawn in magenta even if unticked. */
  pointedSet?: PointedSet | null;
  /** Site or block whose row the user points at, drawn in the same magenta. */
  pointedShape?: THREE.BufferGeometry | null;
  /** Called with the file of the row pointed at in the layers menu, or null. */
  onSurfaceSetPointed?: (file: string | null) => void;
  context?: THREE.BufferGeometry | null;
  terrain?: THREE.BufferGeometry | null;
  /** Plane of the base image. */
  baseImage?: THREE.Object3D | null;
  /** The plane is moved in place, so a new alignment only draws the view again. */
  baseImageAlignment?: Alignment | null;
  /** From 0 to 1. */
  baseImageOpacity?: number;
  onBaseImageOpacityChange?: (opacity: number) => void;

  // The sky, the sun and the frame of the view.
  northDegrees: number;
  /** Where the sun path, the sky dome and the compass ring are drawn. */
  hemisphere: Hemisphere | null;
  /** Sun path of the stored settings. The pane turns it to `northDegrees`. */
  sunPath: SunPathWithNorth | null;
  /** Local origin of the project, subtracted from the score points. */
  localOrigin?: Point3;
  /** A new number frames everything visible. */
  framingRequest: number;

  // The layers of the open step.
  /** Layers shown at first. A change drops the user's ticks. */
  shownByDefault: readonly LayerName[];
  /** Result layers drawn dimmed: out of date, or waiting for a run. */
  dimmedLayers?: readonly LayerName[];
  /** Result layers listed without data, because the last run stopped earlier. */
  missingLayers?: readonly LayerName[];
  /** Text under a missing layer, when the reason is another one. */
  missingLayerNotes?: Partial<Record<LayerName, string>>;

  // The results.
  results?: ViewerResults;
  /** Criteria that are on, for the voxels coloured by criterion. */
  criteria?: readonly CriterionSwatch[];
  /** Mode that the form shows. */
  mode?: string | null;
  /** Whether the analysis was made in the mode that the form shows. */
  analysisCurrent?: boolean;
  /** Progress of the active run from 0 to 1. Null without a run. */
  runProgress?: number | null;
  /** Whether the legend names the parts of the massing. */
  massingLegend?: boolean;
  /** Whether the envelope is see-through even without a massing. */
  envelopeSeeThrough?: boolean;
  /**
   * Height at which one criterion's test surfaces turn grey below. It applies
   * only while `groupId` is the criterion in question.
   */
  testSurfacesCut?: { groupId: string; z: number } | null;
  /** Legend title of a sky dome that does not come from the analysis. */
  skyDomeTitle?: string;
  /**
   * Whether hiding the sky dome is remembered on this computer. False for the
   * sky dome of a study. True if absent.
   */
  skyDomeChoiceRemembered?: boolean;

  // Views.
  viewBand?: ViewBandDrawing | null;
  /**
   * Asks for the band. Set when no band is drawn but the project has painted
   * features. The user can then tick the row of the distant features.
   */
  requestViewBand?: (() => void) | null;
  /** Why no band is drawn although features are painted. */
  viewBandNote?: string | null;
  viewTargets?: ViewTargets | null;
  /**
   * Set while the user paints distant features. The band is then shown, and the
   * sky dome and the sun path are hidden. The user's ticks return afterwards.
   */
  painting?: ViewPainting | null;

  // Simulate, Inspect and the sun tool.
  study?: StudyView | null;
  /** Whether the selected study is out of date, also when it is not drawn. */
  studyOutOfDate?: boolean;
  /** While set, the orientation of the test surfaces replaces the surface sets. */
  inspect?: InspectView | null;
  sunStudy?: SunStudyView | null;
  /** Button of the sun tool and its panel. Null without an open project. */
  sunTool?: { open: boolean; onToggle: () => void; panel: ReactNode } | null;

  // What lies over the view.
  /** Shown in the middle of an empty view. */
  centreContent: ReactNode;
  /** Shown over the view. A function receives the theme of the view. */
  overlayContent?: ReactNode | ((theme: ViewportTheme) => ReactNode);
  /** Drawing tool that needs the scene. */
  sceneTool?: ((scene: ViewerScene) => ReactNode) | null;
  /** Line of the "Out of date" stamp. */
  outOfDateNote?: string;
  /** Button under that line. */
  stampAction?: ReactNode;
}
