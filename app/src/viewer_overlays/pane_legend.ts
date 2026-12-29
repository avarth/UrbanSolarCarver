// What the legend of the 3D pane says about the layers on screen.
import { messages } from "../messages";
import type { LayerName } from "../viewer/scene";
import { sunPathLegend, type SunPathWithNorth } from "../viewer/sun_path";
import type { LegendContent } from "./Legend";
import type { KeptVoxelScale } from "./use_result_layers";
import type { CriterionSwatch, ViewerResults } from "./viewer_pane_types";

interface LegendSources {
  /** Whether the layer is on screen. */
  isShown: (name: LayerName) => boolean;
  results: ViewerResults;
  /** What the kept voxels are coloured by. Null without a carving. */
  voxelScale: KeptVoxelScale | null;
  sunPath: SunPathWithNorth | null;
  /** Title of a sky dome that does not come from the analysis. */
  skyDomeTitle: string | undefined;
  /** Mode that the form shows. */
  mode: string | null;
  /** Whether the analysis was made in that mode. */
  analysisCurrent: boolean;
  /** Whether the band or the targets show how much is still seen. */
  showsStillSeen: boolean;
  criteria: readonly CriterionSwatch[];
  /** One carved voxel in this many is drawn. */
  thinningStep: number;
  /** Whether to name the parts of the massing. */
  namesMassing: boolean;
}

function keptVoxelsLegend({ results: { scorePoints }, voxelScale }: LegendSources): LegendContent["keptVoxels"] {
  if (scorePoints === null || voxelScale === null) return undefined;
  const { mode, score_unit: unit, thinning_step: thinningStep } = scorePoints.header;
  const { heights, cutoff, oneColour } = voxelScale;
  return {
    title: heights ? messages.keptVoxelsHeightTitle : messages.scoreOfModeWithUnit(mode, unit),
    mode, heights, cutoff, plain: oneColour, unit: heights ? "m" : unit || undefined, thinningStep,
  };
}

function skyDomeLegend({ results: { skyDome, scorePoints }, skyDomeTitle, mode, analysisCurrent }: LegendSources): LegendContent["skyDome"] {
  if (skyDome === null) return undefined;
  // The form may show another mode than the one the sky dome was made in. The
  // score points name that mode. Without them, only a current analysis has the
  // mode of the form.
  const analysedMode = scorePoints?.header.mode ?? (analysisCurrent ? mode : null);
  return { title: skyDomeTitle ?? messages.skyDomeLegend(analysedMode), lowestWeight: Math.min(...skyDome.weights), highestWeight: Math.max(...skyDome.weights) };
}

function carvedByCriterionLegend({ results: { carvedByCriterion }, criteria, thinningStep }: LegendSources): LegendContent["carvedByCriterion"] {
  if (carvedByCriterion === null) return undefined;
  const swatches = carvedByCriterion.criterionIds.flatMap((id) => criteria.filter((entry) => entry.id === id));
  return { criteria: swatches.map(({ name, colour }) => ({ name, colour })), thinningStep };
}

/** Return the parts of the legend for the layers on screen. */
export function legendOf(sources: LegendSources): LegendContent {
  const { isShown, sunPath, showsStillSeen, namesMassing } = sources;
  return {
    sunPath: isShown("sun_path") && sunPath ? sunPathLegend(sunPath.path) : undefined,
    keptVoxels: isShown("kept_voxels") ? keptVoxelsLegend(sources) : undefined,
    skyDome: isShown("sky_dome") ? skyDomeLegend(sources) : undefined,
    viewStillSeen: showsStillSeen,
    carvedByCriterion: isShown("carved_by_criterion") ? carvedByCriterionLegend(sources) : undefined,
    massing: namesMassing
      ? { form: isShown("building_massing"), room: isShown("massing_room"), received: isShown("massing_received"), outside: isShown("massing_outside") } : undefined,
  };
}
