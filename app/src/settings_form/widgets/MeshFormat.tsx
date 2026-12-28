// The mesh file format of the carved envelope and the building massing: one of the formats the engine writes, as a row of radio buttons.
import { useId } from "react";
import { messages } from "../../messages";
import type { ControlProps } from "./NumberInput";

/** The name of a mesh format, "ply" as "PLY". */
export const meshFormatName = (format: string) => messages.meshFormatNames[format as keyof typeof messages.meshFormatNames] ?? format.toUpperCase();

interface MeshFormatProps extends ControlProps {
  value: string | null;
  /** The formats the engine writes, from the settings schema. */
  formats: readonly string[];
  onFormat: (format: string) => void;
}

export function MeshFormat({ value, formats, onFormat, inputId, labelId, invalid, describedBy, disabled }: MeshFormatProps) {
  const choiceName = useId();
  return (
    <div role="radiogroup" aria-labelledby={labelId} aria-invalid={invalid} aria-describedby={describedBy} className="setting-choice-row">
      {formats.map((format, index) => (
        <label key={format}>
          <input id={index === 0 ? inputId : undefined} type="radio" name={choiceName} value={format} checked={value === format}
                 disabled={disabled} onChange={() => onFormat(format)} />
          {meshFormatName(format)}
        </label>
      ))}
    </div>
  );
}
