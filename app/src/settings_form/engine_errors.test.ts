// @vitest-environment node
// The errors of the engine's checks of the settings, which the form words by their code, their settings and their values.
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { SERVICE_SETTING_ERROR_CODES } from "../api_client/service_data_for_test";
import { messages } from "../messages";
import { errorOfHiddenSetting, shownConfigErrorOf, WORDED_SETTING_ERRORS } from "./engine_errors";

test("every code a check of the settings can give has a sentence of the interface, and no other code has one", () => {
  expect([...WORDED_SETTING_ERRORS].sort()).toEqual([...SERVICE_SETTING_ERROR_CODES].sort());
});

test("each code gets the interface's sentence from its values, whatever the engine's message says", () => {
  const shown = (code: string, settings: string[], values: Record<string, string | number>, mode = "time-based") => {
    const { settings: shownUnder, message } = shownConfigErrorOf({ field: null, message: "any words", code, settings, values }, mode);
    return { settings: shownUnder, message };
  };
  expect(shown("day_not_in_month", ["end_day"], { day: 31, month: 4, days_in_month: 30 }))
    .toEqual({ settings: ["end_day"], message: "April has 30 days, so the end day cannot be 31." });
  expect(shown("analysis_period_incomplete", ["start_day"], { mode: "benefit" }, "benefit"))
    .toEqual({ settings: ["start_month"], message: "Solar heating needs the whole analysis period: every day, month and hour." });
  expect(shown("weather_file_missing", [], { mode: "irradiance" }, "irradiance"))
    .toEqual({ settings: [], message: "Add a weather file in Inputs to run this mode" });
  expect(shown("location_missing", [], { mode: "time-based" })).toEqual({ settings: [], message: "Set the location in Inputs to run this mode" });
  // Under the three location fields, which leave it to the Location group's note (LocationLead.tsx) and draw no error of their own
  expect(shown("location_partly_given", ["latitude", "longitude", "time_zone"], {}))
    .toEqual({ settings: ["latitude", "longitude", "time_zone"], message: "Enter the latitude, the longitude and the time zone." });
});

test("a removed carving rule is said in the interface's sentence, with what replaces it in the criterion's mode", () => {
  for (const [mode, whatToDo] of [
    ["daylight", "Set a performance to keep to replace it."],
    ["time-based", "Set Shade allowed per voxel to replace it."],
    ["view", "Choose Whole view or Share of the view to replace it."],
  ]) {
    for (const method of ["headtail", "carve_fraction"]) {
      const error = { field: "threshold", message: "any words", code: "threshold_method_removed", settings: ["threshold"], values: { method } };
      expect(shownConfigErrorOf(error, mode)).toMatchObject({
        settings: ["threshold"], message: `The carving rule stored for this criterion no longer exists. ${whatToDo}`,
      });
    }
  }
});

test("the refusal of a stored carve amount says how to take it out, with the section of the help as it is written there", () => {
  // The reset is offered for a project made from an example alone (any other has no example to go back to), by the name of its command
  const text = "This criterion still has a carve amount from an earlier version, which no longer exists. If the project was made from an example, "
    + "Reset to the example in its menu replaces it by a fresh copy. Otherwise see Earlier projects in the help for how to take the old setting out.";
  const error = { field: null, message: "any words", code: "setting_removed", settings: ["carve_fraction"] };
  expect(shownConfigErrorOf(error, "daylight")).toMatchObject({ settings: ["performance_kept"], message: text });
  expect(text).toContain(`made from an example, ${messages.resetProjectToExample} in its menu`);
  expect(readFileSync("../docs/ui.md", "utf8")).toMatch(/^### Earlier projects\r?$/m);
});

test("a field the form does not show is named in plain words, and a hidden setting's label is not said twice", () => {
  expect(shownConfigErrorOf({ field: "mode", message: "mode must be one of the six modes" }, "daylight"))
    .toMatchObject({ settings: [], message: "Mode: mode must be one of the six modes" });
  const ofACheck = shownConfigErrorOf({ field: null, message: "tilted_plane_angle_deg must have length 8", settings: ["tilted_plane_angle_deg"] }, "time-based");
  expect(errorOfHiddenSetting("tilted_plane_angle_deg", ofACheck, "time-based")).toBe("Plane angle must have length 8");
  const ofABound = shownConfigErrorOf({ field: "edge_taper", message: "Input should be greater than or equal to 0" }, "time-based");
  expect(errorOfHiddenSetting("edge_taper", ofABound, "time-based"))
    .toBe("Lower weight near edges: Input should be greater than or equal to 0");
});
