// Develop's allocation as five steps from tall and compact to low and spread: each a button with a building's silhouette, a
// narrow tower at one end and a wide low block at the other, the one in use pressed. The words at the ends name the two extremes;
// each button's name and tooltip says its step. A value between steps (typed in a config file) presses the nearest.
import { messages } from "../../messages";
import type { ControlProps } from "./NumberInput";

/** The allocation of each step: 0 the vertical footprint, 1 the widest footprint allowed. */
export const SHAPE_STEPS = [0, 0.25, 0.5, 0.75, 1] as const;

/** Width and height (of a 32 by 24 box) of each step's silhouette: about the same area, from tall to wide. */
const SILHOUETTES: readonly [number, number][] = [[6, 20], [10, 14], [14, 10], [20, 7], [28, 5]];
const GROUND_Y = 22;

interface ShapeStepsProps extends ControlProps {
  value: number | null;
  ends: readonly string[] | undefined;
  onValue: (value: number) => void;
}

/** The silhouette of step *index* (0 the tallest), as the buttons draw it; Develop's steps compared reuse it. */
export function ShapeSilhouette({ index }: { index: number }) {
  const [width, height] = SILHOUETTES[index];
  return (
    <svg viewBox="0 0 32 24" width="32" height="24" aria-hidden="true" focusable="false" className="shape-silhouette">
      <line x1="1" x2="31" y1={GROUND_Y + 0.5} y2={GROUND_Y + 0.5} className="shape-step-ground" />
      <rect x={16 - width / 2} y={GROUND_Y - height} width={width} height={height} rx="0.5" className="shape-step-body" />
    </svg>
  );
}

export function nearestShapeStep(value: number | null): number {
  const v = value ?? 0.5;
  return SHAPE_STEPS.reduce((best, step) => (Math.abs(step - v) < Math.abs(best - v) ? step : best), SHAPE_STEPS[0]);
}

export function ShapeSteps({ labelId, value, ends, disabled, describedBy, onValue }: ShapeStepsProps) {
  const pressed = nearestShapeStep(value);
  return (
    <>
      <div className="shape-steps" role="group" aria-labelledby={labelId} aria-describedby={describedBy}>
        {SHAPE_STEPS.map((step, index) => {
          return (
            <button key={step} type="button" className="shape-step" aria-pressed={step === pressed} disabled={disabled}
                    aria-label={messages.shapeStepNames[index]} title={messages.shapeStepNames[index]} onClick={() => onValue(step)}>
              <ShapeSilhouette index={index} />
            </button>
          );
        })}
      </div>
      {ends !== undefined && (
        <div className="setting-slider-ends" aria-hidden="true"><span>{ends[0]}</span><span>{ends[1]}</span></div>
      )}
    </>
  );
}
