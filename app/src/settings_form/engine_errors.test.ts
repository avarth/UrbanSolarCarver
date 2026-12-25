// @vitest-environment node
// The engine's wording that engine_errors.ts turns into the interface's sentences, pinned to pydantic_schemas.py: when the
// engine rewords one of these messages this test fails, instead of the form quietly falling back to the generic words.
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { errorOfHiddenSetting, shownConfigErrorOf } from "./engine_errors";

const SCHEMAS = readFileSync("../src/urbansolarcarver/pydantic_schemas.py", "utf8").replaceAll("\r\n", "\n");
const SITE_LOCATION = readFileSync("../src/urbansolarcarver/site_location.py", "utf8").replaceAll("\r\n", "\n");

test("the engine still writes the messages the form says in its own words", () => {
  expect(SCHEMAS).toContain('f"{prefix}_day={day} is invalid for month {month} "\n                        f"(max {max_day} days)"');
  expect(SCHEMAS).toContain('f"mode \'{self.mode}\' requires analysis period fields: {\', \'.join(missing)}"');
  expect(SCHEMAS).toContain('raise ValueError(f"mode \'{self.mode}\' requires epw_path")');
  expect(SCHEMAS).toContain("f\"threshold method '{removed}' was removed. Use 'performance_kept'");
  expect(SCHEMAS).toContain('"carve_fraction was removed. A weighted criterion is set by the performance to keep');
  expect(SITE_LOCATION).toContain('raise ValueError("latitude, longitude and time_zone go together: give all three or none")');
});

test("each of those messages, as the engine renders it, gets the interface's sentence", () => {
  // As Pydantic reports a model validator: no field, "Value error, " in front.
  const shown = (message: string, mode = "time-based") => shownConfigErrorOf(null, `Value error, ${message}`, mode);
  expect(shown("end_day=31 is invalid for month 4 (max 30 days)"))
    .toEqual({ settings: ["end_day"], message: "April has 30 days, so the end day cannot be 31." });
  expect(shown("mode 'benefit' requires analysis period fields: start_day", "benefit"))
    .toEqual({ settings: ["start_month"], message: "Solar heating needs the whole analysis period: every day, month and hour." });
  expect(shown("mode 'irradiance' requires epw_path", "irradiance")).toEqual({ settings: [], message: "Add a weather file in Inputs to run this mode" });
  expect(shown("mode 'time-based' requires epw_path or latitude, longitude and time_zone", "time-based"))
    .toEqual({ settings: [], message: "Set the location in Inputs to run this mode" });
  // Under the three location fields, which leave it to the Location group's note (LocationLead.tsx) and draw no error of their own
  expect(shown("latitude, longitude and time_zone go together: give all three or none"))
    .toEqual({ settings: ["latitude", "longitude", "time_zone"], message: "Enter the latitude, the longitude and the time zone." });
});

test("a removed carving rule in a weighted criterion is said in the interface's sentence", () => {
  const message = "Value error, threshold method 'headtail' was removed. Use 'performance_kept' (the weighted modes), a number (a score cutoff), "
    + "or in the view mode 'view_kept' or 'view_from_height'.";
  for (const mode of ["daylight", "irradiance", "benefit", "radiative_cooling"]) {
    expect(shownConfigErrorOf("threshold", message, mode)).toEqual({
      settings: ["threshold"], message: "The carving rule stored for this criterion no longer exists. Set a performance to keep to replace it.",
    });
  }
  // The other modes have no performance to keep to set
  expect(shownConfigErrorOf("threshold", message, "time-based").message).not.toContain("Set a performance to keep");
});

test("a removed carving rule in a Sun hours or a Views criterion is said in the interface's sentence too, with what replaces it there", () => {
  const message = "Value error, threshold method 'carve_fraction' was removed. Use 'performance_kept' (the weighted modes), a number (a score cutoff), "
    + "or in the view mode 'view_kept' or 'view_from_height'.";
  expect(shownConfigErrorOf("threshold", message, "time-based")).toEqual({
    settings: ["threshold"], message: "The carving rule stored for this criterion no longer exists. Set Shade allowed per voxel to replace it.",
  });
  expect(shownConfigErrorOf("threshold", message, "view")).toEqual({
    settings: ["threshold"], message: "The carving rule stored for this criterion no longer exists. Choose Whole view or Share of the view to replace it.",
  });
});

test("the refusal of a stored carve amount says how to take it out, with the section of the help as it is written there", () => {
  const message = "Value error, carve_fraction was removed. A weighted criterion is set by the performance to keep: use performance_kept (above 0, at most 1), "
    + "or a number as threshold for a score cutoff.";
  const text = "This criterion still has a carve amount from an earlier version, which no longer exists. Reset the project to its example, or see "
    + "Earlier projects in the help for how to take the old setting out.";
  for (const engineMessage of [message, `${message} Take out threshold: carve_fraction as well.`]) {
    expect(shownConfigErrorOf(null, engineMessage, "daylight")).toEqual({ settings: ["performance_kept"], message: text });
  }
  expect(readFileSync("../docs/ui.md", "utf8")).toMatch(/^### Earlier projects\r?$/m);
});

test("a field the form does not show is named in plain words, and a hidden setting's label is not said twice", () => {
  expect(shownConfigErrorOf("mode", "mode must be one of the six modes", "daylight"))
    .toEqual({ settings: [], message: "Mode: mode must be one of the six modes" });
  const generic = shownConfigErrorOf(null, "Value error, tilted_plane_angle_deg must have length 8", "time-based");
  expect(errorOfHiddenSetting("tilted_plane_angle_deg", generic.message, "time-based")).toBe("Plane angle must have length 8");
  expect(errorOfHiddenSetting("edge_taper", "Input should be greater than or equal to 0", "time-based"))
    .toBe("Lower weight near edges: Input should be greater than or equal to 0");
});
