import { act, useState } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { press, renderForTest, type, type RenderedOverlay } from "../../viewer_overlays/render_for_test";
import { NumberInput } from "./NumberInput";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

/** A number field over a value it keeps itself, as a setting's form does: a share in %, above 0 and at most 100, which starts at 70. */
function ShareField({ onValue, mayBeEmpty = false }: { onValue: (value: number | null) => void; mayBeEmpty?: boolean }) {
  const [value, setValue] = useState<number | null>(70);
  const take = (next: number | null) => {
    setValue(next);
    onValue(next);
  };
  return <NumberInput value={value} onValue={take} mayBeEmpty={mayBeEmpty} invalid={false} describedBy={undefined} disabled={false} exclusiveMinimum={0} maximum={100} />;
}

function show(mayBeEmpty = false) {
  const onValue = vi.fn();
  rendered = renderForTest(<ShareField onValue={onValue} mayBeEmpty={mayBeEmpty} />);
  return { input: rendered.container.querySelector("input")!, onValue };
}
const leave = (input: HTMLInputElement) => act(() => { input.dispatchEvent(new FocusEvent("focusout", { bubbles: true })); });

test("a field cleared one digit at a time and left keeps the value from before the editing, not the last digit", () => {
  const { input, onValue } = show();
  type(input, "7");                 // "70" with its last digit deleted
  expect(onValue).toHaveBeenLastCalledWith(7);
  type(input, "");                  // and the other one
  expect(onValue).toHaveBeenLastCalledWith(70);
  leave(input);
  expect(input.value).toBe("70");
});

test("a number typed after the field was cleared is taken", () => {
  const { input, onValue } = show();
  type(input, "7");
  type(input, "");
  type(input, "5");
  expect(onValue).toHaveBeenLastCalledWith(5);
  leave(input);
  expect(input.value).toBe("5");
});

test("a field cleared at once, with nothing typed on the way, passes nothing on", () => {
  const { input, onValue } = show();
  type(input, "");
  expect(onValue).not.toHaveBeenCalled();
  leave(input);
  expect(input.value).toBe("70");
});

test("a setting that may be empty is unset when its field is cleared", () => {
  const { input, onValue } = show(true);
  type(input, "7");
  type(input, "");
  expect(onValue).toHaveBeenLastCalledWith(null);
  leave(input);
  expect(input.value).toBe("");
});

test("a field cleared after Enter keeps the value that Enter confirmed, not the one from before it", () => {
  const { input, onValue } = show();
  type(input, "80");
  press(input, "Enter");            // the editing is done: 80 is the setting's value
  type(input, "8");
  type(input, "");
  expect(onValue).toHaveBeenLastCalledWith(80);
  leave(input);
  expect(input.value).toBe("80");
});
