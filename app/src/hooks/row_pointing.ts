// The row of a list that the pointer or the keyboard focus is in (design/surface-set-hover.md): a surface set's row in the Site box, in
// a criterion's lists or in the Layers menu says so, and the 3D view draws that set while it does.
import { useEffect, useRef, type FocusEvent } from "react";
import { useLatest } from "./use_latest";

// Whether the last input was the keyboard, as browsers decide :focus-visible (which jsdom does not match). Focus moved by the keyboard
// points at a row; focus that a click left in a row, which the browser gives back when the window is focused again, does not. A key
// held with Alt, Ctrl or Meta (Alt+Tab to another window) does not count as the keyboard.
let lastInputWasKeyboard = true;
document.addEventListener("keydown", (event) => {
  if (!event.altKey && !event.ctrlKey && !event.metaKey) lastInputWasKeyboard = true;
}, true);
document.addEventListener("pointerdown", () => {
  lastInputWasKeyboard = false;
}, true);

export interface RowPointingHandlers {
  onPointerEnter: () => void;
  onPointerLeave: () => void;
  onFocus: (event: FocusEvent<HTMLElement>) => void;
  onBlur: (event: FocusEvent<HTMLElement>) => void;
}

/**
 * The handlers that make a row report *onPointed(true)* when the pointer enters it or the keyboard moves the focus into it, and
 * *onPointed(false)* when the pointer leaves it or the focus leaves it. Focus moving from one control of the row to another reports nothing.
 */
export function rowPointingHandlers(onPointed: (pointed: boolean) => void): RowPointingHandlers {
  // The control the focus came from (on focus) or goes to (on blur) is inside the row: the focus moved within it
  const movedWithinRow = (event: FocusEvent<HTMLElement>) => event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget);
  return {
    onPointerEnter: () => onPointed(true),
    onPointerLeave: () => onPointed(false),
    onFocus: (event) => {
      if (lastInputWasKeyboard && !movedWithinRow(event)) onPointed(true);
    },
    onBlur: (event) => {
      if (!movedWithinRow(event)) onPointed(false);
    },
  };
}

/**
 * The handlers of each row of a list, given by a key and the row reported to *report*: (row, true) when it is pointed at, (row, false)
 * when it no longer is. The list keeps the key it reported last: leaving a row that is not that one reports nothing (the focus leaving a
 * row after the pointer entered another), and the list reports (row, false) when it closes while a row of it is pointed at.
 */
export function usePointedRow<Row>(report: (row: Row, pointed: boolean) => void): (key: string, row: Row) => RowPointingHandlers {
  const reported = useRef<{ key: string; row: Row } | null>(null);
  const latestReport = useLatest(report);
  useEffect(() => () => {
    if (reported.current !== null) latestReport.current(reported.current.row, false);
  }, [latestReport]);
  return (key, row) => rowPointingHandlers((pointed) => {
    if (pointed) {
      reported.current = { key, row };
      report(row, true);
    } else if (reported.current?.key === key) {
      reported.current = null;
      report(row, false);
    }
  });
}
