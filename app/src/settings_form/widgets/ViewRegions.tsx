// The regions of a view criterion (setting view_regions): one row per region with its colour, name, the rectangle it covers
// (from and to a bearing, bottom and top an altitude), the distance it starts at and, folded, the level of what is seen.
// A region whose outline is not a rectangle shows its corner count and keeps its outline. A row with a field that is empty or
// not a number, or whose bottom is not below its top, sends nothing; the widget always sends the whole list.
import { useId, useState } from "react";
import { messages } from "../../messages";
import {
  nextRegionColour, nextRegionName, outlineOfRectangle, rectangleOfOutline, type RegionRectangle,
} from "../view_region_shapes";
import { NumberInput, type ControlProps } from "./NumberInput";

/** A region of the view the view mode keeps, as the engine's config holds it. */
export interface ViewRegion {
  name: string;
  outline: [number, number][];
  starts_at_m?: number | null;
  level_m?: number | null;
  colour?: string | null;
}

interface ViewRegionsProps extends ControlProps {
  value: ViewRegion[] | null;
  onRegions: (regions: ViewRegion[]) => void;
  /** The level each region's ground rule used in the last run (m), by position; null for a region without one. */
  levelsUsed?: (number | null)[];
}

const NEW_REGION_RECTANGLE: RegionRectangle = { from: 135, to: 225, bottom: 0, top: 10 };
const NO_COLOUR_SWATCH = "#808080";
const MAX_ALTITUDE = 90;

/** What a row holds while it is edited: the fields as typed, a number field that is empty or not a number as null. */
interface RowFields {
  name: string;
  colour: string | null;
  from: number | null;
  to: number | null;
  bottom: number | null;
  top: number | null;
  startsAt: number | null;
  level: number | null;
}

type NumberFieldName = "from" | "to" | "bottom" | "top" | "startsAt";

const bearingIn360 = (bearing: number) => ((bearing % 360) + 360) % 360;

function fieldsOf(region: ViewRegion): RowFields {
  const rectangle = rectangleOfOutline(region.outline);
  return { name: region.name, colour: region.colour ?? null, from: rectangle?.from ?? null, to: rectangle?.to ?? null,
           bottom: rectangle?.bottom ?? null, top: rectangle?.top ?? null, startsAt: region.starts_at_m ?? null, level: region.level_m ?? null };
}

/** The fields that cannot be sent as they are, and the line that says why when it is more than a missing number. */
function problemsOf(fields: RowFields, isRectangle: boolean): { invalid: Set<keyof RowFields>; line: string | null } {
  const invalid = new Set<keyof RowFields>();
  let line: string | null = null;
  if (fields.name.trim() === "") {
    invalid.add("name");
    line = messages.viewRegions.nameEmpty;
  }
  if (!isRectangle) return { invalid, line };
  const missing = (["from", "to", "bottom", "top"] as const).filter((field) => fields[field] === null);
  for (const field of missing) invalid.add(field);
  if (line === null && missing.length > 0) line = messages.viewRegions.fillIn(missing.map((field) => messages.viewRegions[field]));
  const { from, to, bottom, top } = fields;
  if (missing.length > 0) return { invalid, line };
  if (bottom !== null && top !== null && !(bottom < top && bottom >= -MAX_ALTITUDE && top <= MAX_ALTITUDE)) {
    invalid.add("bottom");
    invalid.add("top");
    line = messages.viewRegions.altitudesProblem;
  } else if (from !== null && to !== null && bearingIn360(from) === bearingIn360(to)) {
    invalid.add("from");
    invalid.add("to");
    line = messages.viewRegions.bearingsProblem;
  }
  return { invalid, line };
}

/** The region the fields stand for: the rectangle's outline (the outline of another shape is kept), and the ground rule keys only when set. */
function regionOf(region: ViewRegion, fields: RowFields, isRectangle: boolean): ViewRegion {
  const { starts_at_m: _startsAt, level_m: _level, colour: _colour, ...kept } = region;
  const next: ViewRegion = { ...kept, name: fields.name };
  if (isRectangle) {
    next.outline = outlineOfRectangle({ from: bearingIn360(fields.from!), to: bearingIn360(fields.to!), bottom: fields.bottom!, top: fields.top! });
  }
  if (fields.colour !== null) next.colour = fields.colour;
  if (fields.startsAt !== null) {
    next.starts_at_m = fields.startsAt;
    if (fields.level !== null) next.level_m = fields.level;
  }
  return next;
}

interface RegionRowProps {
  region: ViewRegion;
  index: number;
  isOnly: boolean;
  levelUsed: number | null;
  firstInputId: string | undefined;
  onlyHintId: string;
  invalid: boolean;
  describedBy: string | undefined;
  disabled: boolean;
  onRegion: (region: ViewRegion) => void;
  onDelete: () => void;
}

function RegionRow({ region, index, isOnly, levelUsed, firstInputId, onlyHintId, invalid, describedBy, disabled, onRegion, onDelete }: RegionRowProps) {
  const lineId = useId();
  const isRectangle = rectangleOfOutline(region.outline) !== null;
  // The fields while one of them cannot be sent; dropped when the region changes from elsewhere or an edit makes it sendable.
  const regionKey = JSON.stringify(region);
  const [draft, setDraft] = useState<{ of: string; fields: RowFields } | null>(null);
  const [levelOpen, setLevelOpen] = useState(region.level_m !== undefined && region.level_m !== null);
  const fields = draft !== null && draft.of === regionKey ? draft.fields : fieldsOf(region);
  const { invalid: invalidFields, line } = problemsOf(fields, isRectangle);
  const edit = (change: Partial<RowFields>) => {
    const next = { ...fields, ...change };
    if (change.startsAt === null) next.level = null;
    const problems = problemsOf(next, isRectangle);
    if (problems.invalid.size === 0) {
      setDraft(null);
      onRegion(regionOf(region, next, isRectangle));
    } else {
      setDraft({ of: regionKey, fields: next });
    }
  };
  const isInvalid = (field: keyof RowFields) => invalid || invalidFields.has(field);
  const text = messages.viewRegions;
  const numberField = (field: NumberFieldName, label: string, unit: string, extra: { placeholder?: string; title?: string } = {}) => (
    <label className="view-region-field" title={extra.title}>
      <span className="view-region-field-label">{label}</span>
      <span className="view-region-field-input">
        <NumberInput className="setting-number" ariaLabel={label} value={fields[field]} mayBeEmpty placeholder={extra.placeholder}
                     invalid={isInvalid(field)} describedBy={line !== null && field !== "startsAt" ? lineId : describedBy}
                     disabled={disabled} onValue={(value) => edit({ [field]: value })} />
        <span className="setting-unit">{unit}</span>
      </span>
    </label>
  );
  return (
    <li className="view-region-row" data-region={index}>
      <div className="view-region-main">
        <input type="color" className="view-region-colour" aria-label={text.colourOf(fields.name)} value={fields.colour ?? NO_COLOUR_SWATCH}
               disabled={disabled} onChange={(event) => edit({ colour: event.target.value })} />
        <input id={firstInputId} type="text" className="setting-number view-region-name" aria-label={text.name} value={fields.name}
               aria-invalid={isInvalid("name")} aria-describedby={describedBy} disabled={disabled} onChange={(event) => edit({ name: event.target.value })} />
        {fields.startsAt !== null && (
          <button type="button" className="view-region-icon-button view-region-toggle" aria-expanded={levelOpen} disabled={disabled}
                  aria-label={levelOpen ? text.hideLevel(fields.name) : text.showLevel(fields.name)} onClick={() => setLevelOpen(!levelOpen)} />
        )}
        <button type="button" className="view-region-icon-button" aria-label={text.delete(fields.name)} aria-describedby={isOnly ? onlyHintId : undefined}
                disabled={disabled || isOnly} onClick={onDelete}><span aria-hidden="true">✕</span></button>
      </div>
      <div className="view-region-numbers">
        {isRectangle ? (
          <>
            {numberField("from", text.from, text.degrees)}
            {numberField("to", text.to, text.degrees)}
            {numberField("bottom", text.bottom, text.degrees)}
            {numberField("top", text.top, text.degrees)}
          </>
        ) : <span className="view-region-outline">{text.outlineOfCorners(region.outline.length)}</span>}
        {numberField("startsAt", text.startsAt, text.metres, { placeholder: text.noStartingDistance, title: text.startsAtHelp })}
      </div>
      {levelOpen && fields.startsAt !== null && (
        <div className="view-region-numbers">
          <label className="view-region-field" title={text.levelHelp}>
            <span className="view-region-field-label">{text.level}</span>
            <span className="view-region-field-input">
              <NumberInput className="setting-number" ariaLabel={text.level} value={fields.level} mayBeEmpty
                           placeholder={levelUsed === null ? undefined : String(levelUsed)}
                           invalid={invalid} describedBy={describedBy} disabled={disabled} onValue={(value) => edit({ level: value })} />
              <span className="setting-unit">{text.metres}</span>
            </span>
          </label>
        </div>
      )}
      {line !== null && <p id={lineId} className="setting-error"><span>{line}</span></p>}
    </li>
  );
}

export function ViewRegions({ value, onRegions, levelsUsed, inputId, labelId, invalid, describedBy, disabled }: ViewRegionsProps) {
  const regions = value ?? [];
  const onlyHintId = useId();
  const add = () => onRegions([...regions, {
    name: nextRegionName(regions.map((region) => region.name)),
    colour: nextRegionColour(regions.map((region) => region.colour)),
    outline: outlineOfRectangle(NEW_REGION_RECTANGLE),
  }]);
  return (
    <div role="group" aria-labelledby={labelId} className="view-regions">
      <ul className="view-region-list">
        {regions.map((region, index) => (
          <RegionRow key={index} region={region} index={index} isOnly={regions.length === 1} levelUsed={levelsUsed?.[index] ?? null}
                     firstInputId={index === 0 ? inputId : undefined} onlyHintId={onlyHintId} invalid={invalid} describedBy={describedBy} disabled={disabled}
                     onRegion={(next) => onRegions(regions.map((previous, position) => (position === index ? next : previous)))}
                     onDelete={() => onRegions(regions.filter((_, position) => position !== index))} />
        ))}
      </ul>
      {regions.length === 1 && <p id={onlyHintId} className="setting-note">{messages.viewRegions.needsOne}</p>}
      <button type="button" className="view-region-add" disabled={disabled} onClick={add}>+ {messages.viewRegions.add}</button>
    </div>
  );
}
