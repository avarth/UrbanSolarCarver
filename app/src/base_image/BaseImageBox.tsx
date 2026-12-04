// The Base image panel (design/base-image.md, 3 and 4.1), opened by the view toolbar's Base image button in every workspace and
// lying under the sun's panel: the user's own map or plan under the model. Without an
// image it offers Add; with one it shows the file's name and size in pixels, Replace and Remove, the numbers that place it
// (Centre X and Y in metres, Scale in metres per pixel with the image's width in metres beside it, Rotate in degrees against north),
// each committed on Enter or on leaving the field, the tools that align it in the view (the open one shown pressed), Reset, Undo and
// Redo. A number that cannot place the image, or a change the service refuses, is said under them.
import { useId, useRef, useState } from "react";
import { messages } from "../messages";
import { formattedNumber, groupedDigits } from "../format_numbers";
import { ProblemLine } from "../common/dialogs";
import type { BaseImageState } from "../workspace/use_base_image";
import { normalisedTurn, northSettingFromImage, shownTurn, typedNumber, widthMetres, withShownTurn, withWidthMetres, type Alignment, type ImageSize } from "./alignment";
import type { AlignToolKind } from "./align_tool";
import { ALIGN_TOOL_NAMES } from "./BaseImageAligner";
import "../theme/panels.css";
import "./base_image.css";

const IMAGE_FILE_TYPES = "image/png,image/jpeg";
const MIN_SHOWN_TURN_FOR_NORTH = 0.05;   // a rotation this small or smaller is already north-up
const SCALE_SIGNIFICANT_DIGITS = 4;     // a scale of a few millimetres a pixel still shows its digits
const COORDINATE_FIELD_CHARACTERS = 10;   // "-4198765.43" and a little more
const SHORT_FIELD_CHARACTERS = 7;         // "-180.55", "0.002468", "1234.56"
const PLAN_DECIMALS = 2;                // a coordinate or a width in metres, to the centimetre

interface BaseImageBoxProps {
  state: BaseImageState;
  /** The north shown: Rotate is shown against it. */
  northDeg: number;
  /** Why the image cannot be changed now (a run in progress); null when it can. */
  disabledReason: string | null;
  /** The alignment tool open in the view; null or absent: none. */
  activeTool?: AlignToolKind | null;
  onStartTool: (tool: AlignToolKind) => void;
  /** Sets north so that the image's top points north (design/base-image.md, 5). */
  onUseImageNorth: () => void;
  /** Closes the panel (the × of its header). */
  onClose: () => void;
}

const TOOLS: AlignToolKind[] = ["match", "scale", "turn", "move"];

/** The scale in metres per pixel to 4 significant digits ("0.05", "0.002468"). */
function scaleText(metresPerPixel: number): string {
  return String(Number(metresPerPixel.toPrecision(SCALE_SIGNIFICANT_DIGITS)));
}

/** A length in metres to the centimetre, digits not grouped, so that the text can be edited and read back: 412345.6 is "412345.60". */
function metresText(metres: number): string {
  const text = metres.toFixed(PLAN_DECIMALS);
  return Number(text) === 0 ? (0).toFixed(PLAN_DECIMALS) : text;     // -0.001 is "0.00", not "-0.00"
}

export function BaseImageBox({ state, northDeg, disabledReason, activeTool = null, onStartTool, onUseImageNorth, onClose }: BaseImageBoxProps) {
  const titleId = useId();
  const picker = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [askingNorth, setAskingNorth] = useState(false);
  const disabled = disabledReason !== null || busy;
  const { info, size, alignment, removal } = state;
  // The size the plane and the numbers use is the decoded one (it follows the file's EXIF orientation); the stored one before it is known
  const shownSize = size ?? (info === null ? null : { width: info.width_px, height: info.height_px });

  /** Runs a change of the file or of where it lies, showing the reason it was refused; the buttons wait for it. */
  const change = async (action: () => Promise<string | null>) => {
    setBusy(true);
    setProblem(null);
    try {
      setProblem(await action());
    } finally {
      setBusy(false);
    }
  };
  // A typed number: the fields stay enabled (a field disabled under the caret would lose it and commit again)
  const apply = (next: Alignment) => {
    setProblem(null);
    void state.apply(next).then(setProblem);
  };
  const stepThrough = (step: () => void) => {
    setProblem(null);
    step();
  };
  const chosen = (files: FileList | null) => {
    const file = files?.[0];
    if (file !== undefined) void change(() => state.add(file));
  };

  const addButton = (
    <button type="button" className="input-add" disabled={disabled} onClick={() => picker.current?.click()}>
      {info === null ? messages.baseImageAdd : messages.baseImageReplace}
    </button>
  );
  return (
    <section className="base-image-box" aria-labelledby={titleId}>
      <input ref={picker} type="file" hidden accept={IMAGE_FILE_TYPES}
             onChange={(event) => { chosen(event.target.files); event.target.value = ""; }} />
      <div className="base-image-header">
        <h2 id={titleId} className="base-image-title">{messages.baseImageTitle}</h2>
        <button type="button" className="base-image-close" aria-label={messages.baseImageClose} title={messages.baseImageClose} onClick={onClose}>
          <span aria-hidden="true">×</span>
        </button>
      </div>
      {info === null && <p className="input-box-hint">{messages.baseImageHint}</p>}
      {info === null && <div className="base-image-add">{addButton}</div>}
      {info !== null && (
        <div className="base-image-file">
          <div>
            <div className="input-file-name">{info.file_name}</div>
            <div className="input-file-detail">{shownSize !== null && messages.baseImagePixelSize(groupedDigits(shownSize.width), groupedDigits(shownSize.height))}</div>
          </div>
          <span className="site-box-actions">
            {addButton}
            <button type="button" className="input-add" disabled={disabled} onClick={() => void change(state.remove)}>{messages.baseImageRemove}</button>
          </span>
        </div>
      )}
      {info !== null && alignment !== null && size !== null && (
        <AlignmentFields alignment={alignment} size={size} northDeg={northDeg} disabled={disabled} onApply={apply} onRefuse={setProblem} />
      )}
      {info !== null && alignment !== null && Math.abs(shownTurn(alignment, northDeg)) >= MIN_SHOWN_TURN_FOR_NORTH && (
        <div className="base-image-north">
          {!askingNorth && (
            <button type="button" className="link-button" disabled={disabled} onClick={() => setAskingNorth(true)}>{messages.baseImageUseNorth}</button>
          )}
          {askingNorth && (
            <>
              <p className="base-image-north-question">
                {messages.baseImageNorthQuestion(formattedNumber(northSettingFromImage(alignment)), formattedNumber(northDeg))}
              </p>
              <span className="site-box-actions">
                <button type="button" className="secondary-button" disabled={disabled}
                        onClick={() => { setAskingNorth(false); onUseImageNorth(); }}>{messages.baseImageChangeNorth}</button>
                <button type="button" className="secondary-button" onClick={() => setAskingNorth(false)}>{messages.baseImageCancel}</button>
              </span>
            </>
          )}
        </div>
      )}
      {info !== null && (
        <div className="base-image-actions">
          {TOOLS.map((kind) => (
            <button key={kind} type="button" className="secondary-button" aria-pressed={activeTool === kind} disabled={disabled || alignment === null}
                    onClick={() => onStartTool(kind)}>
              {ALIGN_TOOL_NAMES[kind]}
            </button>
          ))}
          <button type="button" className="secondary-button" title={messages.baseImageResetTitle} disabled={disabled || alignment === null}
                  onClick={() => void change(state.reset)}>
            {messages.baseImageReset}
          </button>
          <button type="button" className="secondary-button" disabled={disabled || !state.canUndo} onClick={() => stepThrough(state.undo)}>{messages.baseImageUndo}</button>
          <button type="button" className="secondary-button" disabled={disabled || !state.canRedo} onClick={() => stepThrough(state.redo)}>{messages.baseImageRedo}</button>
        </div>
      )}
      {removal !== null && (
        <p className="input-box-removed" role="status">
          {messages.baseImageRemoved(removal.name)}{" "}
          <button type="button" className="link-button" disabled={disabled} onClick={() => void change(removal.undo)}>{messages.undoRemoval}</button>
        </p>
      )}
      <ProblemLine problem={state.decodeProblem} />
      <ProblemLine problem={problem} />
      {disabledReason !== null && <p className="input-box-reason">{disabledReason}</p>}
    </section>
  );
}

interface AlignmentFieldsProps {
  alignment: Alignment;
  size: ImageSize;
  northDeg: number;
  disabled: boolean;
  onApply: (next: Alignment) => void;
  /** A typed number that cannot place the image: the sentence that says why. */
  onRefuse: (reason: string) => void;
}

/** The numbers (Width after Scale). Each typed value is checked here; a value that can place the image is applied whole. */
function AlignmentFields({ alignment, size, northDeg, disabled, onApply, onRefuse }: AlignmentFieldsProps) {
  const positive = (refusal: string, place: (value: number) => Alignment) => (value: number) => {
    if (value > 0) onApply(place(value));
    else onRefuse(refusal);
  };
  return (
    <div className="base-image-numbers">
      <NumberField label={messages.baseImageCentreX} unit="m" characters={COORDINATE_FIELD_CHARACTERS} shown={metresText(alignment.centre_x)} disabled={disabled}
                   notNumber={messages.baseImageCentreNotNumber} onRefuse={onRefuse} onCommit={(centre_x) => onApply({ ...alignment, centre_x })} />
      <NumberField label={messages.baseImageCentreY} unit="m" characters={COORDINATE_FIELD_CHARACTERS} shown={metresText(alignment.centre_y)} disabled={disabled}
                   notNumber={messages.baseImageCentreNotNumber} onRefuse={onRefuse} onCommit={(centre_y) => onApply({ ...alignment, centre_y })} />
      <NumberField label={messages.baseImageScale} unit="m/px" characters={SHORT_FIELD_CHARACTERS} shown={scaleText(alignment.metres_per_pixel)} disabled={disabled}
                   notNumber={messages.baseImageScaleNotPositive} onRefuse={onRefuse}
                   onCommit={positive(messages.baseImageScaleNotPositive, (metres_per_pixel) => ({ ...alignment, metres_per_pixel }))} />
      <NumberField label={messages.baseImageWidth} unit="m" characters={SHORT_FIELD_CHARACTERS} shown={metresText(widthMetres(alignment, size))} disabled={disabled}
                   notNumber={messages.baseImageWidthNotPositive} onRefuse={onRefuse}
                   onCommit={positive(messages.baseImageWidthNotPositive, (width) => withWidthMetres(alignment, size, width))} />
      <NumberField label={messages.baseImageRotate} unit="°" characters={SHORT_FIELD_CHARACTERS} shown={formattedNumber(shownTurn(alignment, northDeg))} disabled={disabled}
                   notNumber={messages.baseImageRotateNotNumber} onRefuse={onRefuse}
                   onCommit={(turn) => onApply(withShownTurn(alignment, normalisedTurn(turn), northDeg))} />
    </div>
  );
}

interface NumberFieldProps {
  label: string;
  unit: string;
  /** How many characters the field shows at once, so that its whole value is visible. */
  characters: number;
  /** The value as shown; the field shows it again whenever it changes. */
  shown: string;
  disabled: boolean;
  /** Said when the text typed is not a number. */
  notNumber: string;
  onRefuse: (reason: string) => void;
  onCommit: (value: number) => void;
}

/**
 * A number typed and committed on Enter or on leaving the field. Text left as shown commits nothing, nor does the same text committed
 again without an edit (Enter, then leaving the field before the service has answered).
 */
function NumberField({ label, unit, characters, shown, disabled, notNumber, onRefuse, onCommit }: NumberFieldProps) {
  const [text, setText] = useState(shown);
  const [lastShown, setLastShown] = useState(shown);
  const [committed, setCommitted] = useState<string | null>(null);
  if (lastShown !== shown) {
    setLastShown(shown);
    setText(shown);
    setCommitted(null);
  }
  const commit = () => {
    const trimmed = text.trim();
    if (trimmed === shown || trimmed === committed) return;
    const value = typedNumber(trimmed);
    if (!Number.isFinite(value)) {
      onRefuse(notNumber);
      return;
    }
    setCommitted(trimmed);
    onCommit(value);
  };
  return (
    <label className="base-image-number">
      <span className="base-image-number-label">{label}</span>
      <input type="text" inputMode="decimal" value={text} aria-label={label} disabled={disabled} style={{ width: `${characters}ch` }}
             onChange={(event) => { setText(event.target.value); setCommitted(null); }} onBlur={commit}
             onKeyDown={(event) => { if (event.key === "Enter") commit(); }} />
      <span className="base-image-number-unit">{unit}</span>
    </label>
  );
}
