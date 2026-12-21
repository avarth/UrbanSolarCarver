// The plane angle of the angle rule (UX 7): one angle for every test surface, or one per compass direction the test surfaces
// face, in the engine's order [N, NE, E, SE, S, SW, W, NW]. Each can be typed as an angle or as a height-to-width ratio (rules
// such as "1.5 times the street's width"): the ratio is turned into the angle at once, and the angle is all that is stored, so a
// project opened again shows angles until the ratio is chosen again.
import { useId, useState } from "react";
import { messages } from "../../messages";
import { angleOfRatio, ratioOfAngle } from "../plane_ratio";
import { NumberInput, type ControlProps } from "./NumberInput";
import { RangeSlider } from "./RangeSlider";

const DIRECTION_COUNT = 8;
const ANGLE_SLIDER = { low: 0, high: 90, step: 1 };

interface TiltedPlaneAnglesProps extends ControlProps {
  value: number | number[] | null;
  /** The angle the directions start from when the user switches from one angle to one per direction without an angle set. */
  startingAngle: number | null;
  unit: string;
  onAngles: (value: number | number[] | null) => void;
}

export function TiltedPlaneAngles({ value, startingAngle, unit, onAngles, inputId, labelId, invalid, describedBy, disabled }: TiltedPlaneAnglesProps) {
  const choiceName = useId();
  const givenAsName = useId();
  const [asRatio, setAsRatio] = useState(false);
  const perDirection = Array.isArray(value);
  const firstAngle = Array.isArray(value) ? (value[0] ?? null) : value;
  const chooseOneAngle = () => onAngles(firstAngle);
  const choosePerDirection = () => onAngles(Array(DIRECTION_COUNT).fill(firstAngle ?? startingAngle ?? 0));
  const ratioOf = (angle: number | null) => (angle === null ? null : ratioOfAngle(angle));
  const angleOf = (ratio: number | null) => (ratio === null ? null : angleOfRatio(ratio));
  return (
    <div role="group" aria-labelledby={labelId} className="setting-angles">
      <div className="setting-choice-row">
        <label><input type="radio" name={choiceName} value="one" checked={!perDirection} disabled={disabled} onChange={chooseOneAngle} />
          {messages.oneAngle}</label>
        <label><input type="radio" name={choiceName} value="per_direction" checked={perDirection} disabled={disabled} onChange={choosePerDirection} />
          {messages.oneAnglePerDirection}</label>
      </div>
      <div className="setting-choice-row" role="radiogroup" aria-label={messages.planeGivenAs}>
        <label><input type="radio" name={givenAsName} value="angle" checked={!asRatio} disabled={disabled} onChange={() => setAsRatio(false)} />
          {messages.planeGivenAsAngle}</label>
        <label><input type="radio" name={givenAsName} value="ratio" checked={asRatio} disabled={disabled} onChange={() => setAsRatio(true)} />
          {messages.planeGivenAsRatio}</label>
      </div>
      {perDirection ? (
        <div className="setting-angle-grid">
          {messages.compassDirections.map((direction, index) => (
            <label key={direction} className="setting-angle-direction">
              <span>{direction}</span>
              <NumberInput id={index === 0 ? inputId : undefined} className="setting-number setting-number-short"
                           ariaLabel={asRatio ? messages.ratioTowards(direction) : messages.angleTowards(direction)}
                           value={asRatio ? ratioOf(value[index] ?? null) : (value[index] ?? null)} mayBeEmpty={false} minimum={asRatio ? 0 : undefined}
                           invalid={invalid} describedBy={describedBy} disabled={disabled}
                           onValue={(typed) => onAngles(value.map((previous, position) => (position === index ? (asRatio ? angleOfRatio(typed!) : typed!) : previous)))} />
              <span className="setting-unit">{asRatio ? messages.ratioToOne : unit}</span>
            </label>
          ))}
        </div>
      ) : asRatio ? (
        <div className="setting-angle-direction">
          <NumberInput id={inputId} className="setting-number setting-number-short" ariaLabelledBy={labelId} value={ratioOf(firstAngle)} mayBeEmpty minimum={0}
                       invalid={invalid} describedBy={describedBy} disabled={disabled} onValue={(ratio) => onAngles(angleOf(ratio))} />
          <span className="setting-unit">{messages.ratioToOne}</span>
          {firstAngle !== null && <span className="setting-unit">{messages.ratioAsAngle(firstAngle, unit)}</span>}
        </div>
      ) : (
        <RangeSlider value={firstAngle} slider={ANGLE_SLIDER} engineRange={{}} mayBeEmpty unit={unit} onValue={onAngles} inputId={inputId} labelId={labelId}
                     invalid={invalid} describedBy={describedBy} disabled={disabled} />
      )}
    </div>
  );
}
