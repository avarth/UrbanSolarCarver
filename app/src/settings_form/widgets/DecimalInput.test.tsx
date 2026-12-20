// @vitest-environment jsdom
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { renderForTest, type } from "../../viewer_overlays/render_for_test";
import { typedNumber } from "../../format_numbers";
import { DecimalInput } from "./DecimalInput";

let rendered: ReturnType<typeof renderForTest> | null = null;
afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const field = () => rendered!.container.querySelector("input")!;
const press = (key: string) => act(() => field().dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })));

test("a number is read with a comma or a point for its decimals, whatever the computer's language, and without its digit groups", () => {
  expect([typedNumber("1,5"), typedNumber("1.5"), typedNumber("-0,25"), typedNumber("31\u202f400"), typedNumber(" 7 ")]).toEqual([1.5, 1.5, -0.25, 31400, 7]);
  expect([typedNumber(""), typedNumber("abc"), typedNumber("-")]).toEqual([NaN, NaN, NaN]);
});

test("the field is of text, so the browser does not write its decimals in the computer's language, and asks a phone for the number keys", () => {
  rendered = renderForTest(<DecimalInput value="1.5" onText={() => {}} />);
  expect([field().type, field().getAttribute("inputmode"), field().value]).toEqual(["text", "decimal", "1.5"]);
  const onText = vi.fn();
  rendered.rerender(<DecimalInput value="1.5" onText={onText} />);
  type(field(), "2,5");
  expect(onText).toHaveBeenCalledExactlyOnceWith("2,5");
});

test("the up and down arrows change the number by 1, within the bounds", () => {
  const onText = vi.fn();
  rendered = renderForTest(<DecimalInput value="1,5" lowest={0} highest={3} onText={onText} />);
  press("ArrowUp");
  press("ArrowDown");
  rendered.rerender(<DecimalInput value="0.5" lowest={0} highest={3} onText={onText} />);
  press("ArrowDown");
  rendered.rerender(<DecimalInput value="2.9" lowest={0} highest={3} onText={onText} />);
  press("ArrowUp");
  expect(onText.mock.calls.map(([text]) => text)).toEqual(["2.5", "0.5", "0", "3"]);
});

test("an arrow in an empty field starts from the lowest value, else from 0; other keys are the caller's", () => {
  const onText = vi.fn(), onKeyDown = vi.fn();
  rendered = renderForTest(<DecimalInput value="" lowest={5} onText={onText} onKeyDown={onKeyDown} />);
  press("ArrowUp");
  rendered.rerender(<DecimalInput value="" onText={onText} onKeyDown={onKeyDown} />);
  press("ArrowUp");
  expect(onText.mock.calls.map(([text]) => text)).toEqual(["5", "1"]);
  press("Enter");
  expect(onKeyDown).toHaveBeenCalledTimes(3);
});
