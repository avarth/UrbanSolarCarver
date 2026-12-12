import { act, useState } from "react";
import { afterEach, expect, test } from "vitest";
import { movePointer, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { rowPointingHandlers, usePointedRow } from "./row_pointing";
import { useChangedDuringRender } from "./use_changed_during_render";
import { useKeyedValue } from "./use_keyed_value";
import { useLatest } from "./use_latest";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

test("a keyed value stays the same object while its key does, and is the new one at once when the key changes", () => {
  const seen: number[][] = [];
  function Probe({ point }: { point: number[] }) {
    seen.push(useKeyedValue(point, point.join(",")));
    return null;
  }
  rendered = renderForTest(<Probe point={[1, 2]} />);
  const first = seen[0];
  rendered.rerender(<Probe point={[1, 2]} />);
  expect(seen.at(-1)).toBe(first);
  rendered.rerender(<Probe point={[3, 4]} />);
  expect(seen.at(-1)).toEqual([3, 4]);
});

test("a change is seen in the same render, with the value before; an equal value or the first render is not a change", () => {
  const changes: [string, string][] = [];
  let shown = "";
  function Probe({ value }: { value: string }) {
    const [adjusted, setAdjusted] = useState("start");
    useChangedDuringRender(value, (before) => {
      changes.push([before, value]);
      setAdjusted(`after ${before}`);
    });
    shown = adjusted;
    return null;
  }
  rendered = renderForTest(<Probe value="a" />);
  rendered.rerender(<Probe value="a" />);
  expect(changes).toEqual([]);
  rendered.rerender(<Probe value="b" />);
  expect(changes).toEqual([["a", "b"]]);
  expect(shown).toBe("after a");
});

test("with a value before given, the first render compares with it", () => {
  const changes: boolean[] = [];
  function Probe({ open }: { open: boolean }) {
    useChangedDuringRender(open, (before) => { changes.push(before); }, { before: false });
    return null;
  }
  rendered = renderForTest(<Probe open />);
  expect(changes).toEqual([false]);
});

test("the latest value is there for a callback made in an earlier render", () => {
  let readLater: (() => string) | null = null;
  function Probe({ name }: { name: string }) {
    const latest = useLatest(name);
    const [read] = useState(() => () => latest.current);
    readLater = read;
    return null;
  }
  rendered = renderForTest(<Probe name="first" />);
  rendered.rerender(<Probe name="second" />);
  expect(readLater!()).toBe("second");
});

test("a row reports being pointed at on pointer enter and focus, and not when focus moves inside it", () => {
  const reports: boolean[] = [];
  rendered = renderForTest(
    <div>
      <div className="row" {...rowPointingHandlers((pointed) => reports.push(pointed))}><button>first</button><button>second</button></div>
      <button>outside</button>
    </div>);
  const row = rendered.container.querySelector(".row")!;
  const [first, second, outside] = [...rendered.container.querySelectorAll("button")];
  movePointer(null, row);
  movePointer(row, null);
  expect(reports).toEqual([true, false]);
  act(() => first.focus());
  act(() => second.focus());
  expect(reports).toEqual([true, false, true]);
  act(() => outside.focus());
  expect(reports).toEqual([true, false, true, false]);
});

test("a list reports the row it points at, leaves only the row it reported, and clears it when it closes", () => {
  const reports: [string, boolean][] = [];
  function List() {
    const pointRow = usePointedRow<string>((row, pointed) => reports.push([row, pointed]));
    return (
      <div>
        {["a", "b"].map((row) => <div key={row} className={row} {...pointRow(row, row)}><button>{row}</button></div>)}
        <button>outside</button>
      </div>);
  }
  rendered = renderForTest(<List />);
  const [a, b] = [".a", ".b"].map((selector) => rendered!.container.querySelector(selector)!);
  movePointer(null, a);
  movePointer(a, b);
  expect(reports).toEqual([["a", true], ["a", false], ["b", true]]);
  // Focus leaving a, while the pointer is on b, does not take b away
  act(() => a.querySelector("button")!.focus());
  movePointer(null, b);
  act(() => rendered!.container.querySelector<HTMLButtonElement>("div > button")!.focus());
  expect(reports.at(-1)).toEqual(["b", true]);
  rendered.unmount();
  rendered = null;
  expect(reports.at(-1)).toEqual(["b", false]);
});

test("focus that a click leaves in a row, and that comes back with the window, does not point at it; focus by the keyboard does", () => {
  const reports: boolean[] = [];
  rendered = renderForTest(
    <div>
      <div className="row" {...rowPointingHandlers((pointed) => reports.push(pointed))}><button>switch</button></div>
      <button>outside</button>
    </div>);
  const [inRow, outside] = [...rendered.container.querySelectorAll("button")];
  act(() => {
    inRow.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true }));
    inRow.focus();
  });
  act(() => outside.focus());
  act(() => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Alt", altKey: true })));      // Alt+Tab to another window and back
  act(() => inRow.focus());
  expect(reports.filter((pointed) => pointed)).toHaveLength(0);         // leaving reports false, which is harmless
  act(() => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab" })));
  act(() => outside.focus());
  act(() => inRow.focus());
  expect(reports.filter((pointed) => pointed)).toHaveLength(1);
});
