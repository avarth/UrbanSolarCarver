// The legend of UX 8.1 and 8.2, bottom right of the 3D view: the colourings on screen and their units.
import { messages } from "../messages";
import { formattedNumber, formatPercent, withUnit } from "../format_numbers";
import { cividis, keptScoreRange, sunRamp } from "../viewer/colour_scales";
import type { ViewportTheme } from "../viewer/scene";
import "./overlays.css";

export interface LegendContent {
  /** *plain*: the kept voxels are drawn in one colour (keptVoxelColouring has no range), so the legend names them and draws no ramp. */
  keptVoxels?: { title: string; mode?: string; heights?: boolean; plain?: boolean; cutoff: number; unit?: string; thinningStep: number };
  skyDome?: { title: string; lowestWeight: number; highestWeight: number };
  /** The band of the view features shows how much of each square of the run is still seen: the ramp from 0 to 100 %. */
  viewStillSeen?: boolean;
  sunPath?: string;                              // sunPathLegend(sunPath)
  carvedByCriterion?: { criteria: { name: string; colour: string }[]; thinningStep: number };     // one swatch and name per criterion that was on
  /** Develop's massing: which of its parts are drawn (the buildable form, the extra, the floors received, the floors cut). */
  massing?: { form: boolean; room: boolean; received: boolean; outside: boolean };
}

interface LegendProps {
  content: LegendContent;
  theme: ViewportTheme;
}

const RAMP_STOPS = 11;

function rampGradient(colourAt: (t: number) => string): string {
  const stops = Array.from({ length: RAMP_STOPS }, (_, stop) => colourAt(stop / (RAMP_STOPS - 1)));
  return `linear-gradient(to right, ${stops.join(", ")})`;
}

function Ramp({ colourAt, low, high }: { colourAt: (t: number) => string; low: string; high: string }) {
  return (
    <>
      <div className="viewer-legend-ramp" style={{ background: rampGradient(colourAt) }} aria-hidden="true" />
      <div className="viewer-legend-ramp-ends"><span>{low}</span><span>{high}</span></div>
    </>
  );
}

/** The range of the kept voxels: a ramp from 0 to the cutoff, or, when the range is a single value, that value for all of them. */
function KeptVoxelsRange({ cutoff, unit }: { cutoff: number; unit?: string }) {
  const [low, high] = keptScoreRange(cutoff);
  if (low === high) {
    return <p className="viewer-legend-single-value">{messages.keptVoxelsSingleValue(withUnit(formattedNumber(low), unit))}</p>;
  }
  return <Ramp colourAt={cividis} low={formattedNumber(low)} high={formattedNumber(high)} />;
}

export function Legend({ content, theme }: LegendProps) {
  const { keptVoxels, skyDome, viewStillSeen, sunPath, carvedByCriterion, massing } = content;
  const massingParts = massing === undefined ? [] : (["form", "room", "received", "outside"] as const).filter((part) => massing[part]);
  if (!keptVoxels && !skyDome && !viewStillSeen && !sunPath && !carvedByCriterion && massingParts.length === 0) return null;
  return (
    <div className="viewer-overlay viewer-legend" data-viewport-theme={theme} role="group" aria-label={messages.legend}>
      {keptVoxels && (
        <section>
          {keptVoxels.plain || keptVoxels.mode === "tilted_plane" || (keptVoxels.mode === "time-based" && keptVoxels.cutoff === 0) ? (
            <>
              <h3>{messages.keptVoxelsPlain}</h3>
              {keptVoxels.mode === "time-based" && <p className="viewer-muted">{messages.keptVoxelsCastNoShade}</p>}
            </>
          ) : (
            <>
              <h3>{keptVoxels.title}</h3>
              <KeptVoxelsRange cutoff={keptVoxels.cutoff} unit={keptVoxels.unit} />
              <p className="viewer-muted">
                {(keptVoxels.heights ? messages.keptVoxelsHeightNote : messages.keptVoxelsNote)(withUnit(formattedNumber(keptVoxels.cutoff), keptVoxels.unit))}
              </p>
            </>
          )}
          {keptVoxels.thinningStep > 1 && <p className="viewer-muted">{messages.thinnedVoxels(keptVoxels.thinningStep)}</p>}
        </section>
      )}
      {carvedByCriterion && (
        <section>
          <h3>{messages.carvedByCriterionLegend}</h3>
          <ul className="viewer-criterion-legend">
            {carvedByCriterion.criteria.map((criterion, position) => (
              <li key={position}>
                <span className="viewer-criterion-swatch" style={{ background: criterion.colour }} aria-hidden="true" />
                {criterion.name}
              </li>
            ))}
          </ul>
          {carvedByCriterion.thinningStep > 1 && <p className="viewer-muted">{messages.thinnedVoxels(carvedByCriterion.thinningStep)}</p>}
        </section>
      )}
      {massingParts.length > 0 && (
        <section>
          <h3>{messages.massingLegend.title}</h3>
          <ul className="viewer-criterion-legend viewer-massing-legend">
            {massingParts.map((part) => (
              <li key={part}>
                <span className={`viewer-criterion-swatch viewer-massing-swatch-${part}`} aria-hidden="true" />
                <span><strong>{messages.massingLegend[part][0]}</strong> {messages.massingLegend[part][1]}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {skyDome && (
        <section>
          <h3>{skyDome.title}</h3>
          <Ramp colourAt={(t) => sunRamp(t, theme)} low={formattedNumber(skyDome.lowestWeight)} high={formattedNumber(skyDome.highestWeight)} />
        </section>
      )}
      {viewStillSeen && (
        <section>
          <h3>{messages.viewStillSeenLegend}</h3>
          <Ramp colourAt={cividis} low={formatPercent(0)} high={formatPercent(100)} />
        </section>
      )}
      {sunPath && (
        <section>
          <p><span className="viewer-sun-path-swatch" aria-hidden="true" />{sunPath}</p>
        </section>
      )}
    </div>
  );
}
