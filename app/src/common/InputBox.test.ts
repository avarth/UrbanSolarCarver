import { expect, test } from "vitest";
import { ApiError } from "../api_client/client";
import { inputProblemText } from "./InputBox";

test("a file refused because of a run says so; another conflict keeps the service's reason", () => {
  expect(inputProblemText(new ApiError(409, { detail: "A run of project 'p' is active.", run_active: true }), "block.obj")).toBe("A run is in progress");
  expect(inputProblemText(new ApiError(409, { detail: "block.obj is in use." }), "block.obj")).toBe("block.obj is in use.");
});
