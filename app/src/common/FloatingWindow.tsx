// A window that floats over the app and is not modal: dragged by its title bar, resized from its lower right corner, kept inside the
// browser window, closed with its button (Escape does not close it, so a key meant for something inside it never does). Its place
// and size are remembered in this browser under *storageKey*. The view features' window is the first (view_features/).
import { useEffect, useId, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";
import "./floating_window.css";

interface Frame {
  x: number;
  y: number;
  width: number;
  height: number;
}

const MIN_WIDTH = 360;
const MIN_HEIGHT = 240;
const DEFAULT_EDGE_GAP = 24;
const DEFAULT_TOP = 64;

export interface FloatingWindowProps {
  title: string;
  onClose: () => void;
  /** Where this browser keeps the window's place and size. */
  storageKey: string;
  /** The size the window has the first time. */
  initial: { width: number; height: number };
  children: ReactNode;
}

const hold = (value: number, lowest: number, highest: number) => Math.max(lowest, Math.min(value, highest));

/** *frame* with its size and place held inside the browser window (the size first: a window larger than the page shrinks to it). */
function keptInside(frame: Frame): Frame {
  const width = hold(frame.width, Math.min(MIN_WIDTH, window.innerWidth), window.innerWidth);
  const height = hold(frame.height, Math.min(MIN_HEIGHT, window.innerHeight), window.innerHeight);
  return { width, height, x: hold(frame.x, 0, window.innerWidth - width), y: hold(frame.y, 0, window.innerHeight - height) };
}

function remembered(storageKey: string): Frame | null {
  try {
    const stored = JSON.parse(window.localStorage.getItem(storageKey) ?? "null") as Partial<Frame> | null;
    if (stored === null || ![stored.x, stored.y, stored.width, stored.height].every((value) => typeof value === "number" && Number.isFinite(value))) return null;
    return stored as Frame;
  } catch {
    return null;
  }
}

function remember(storageKey: string, frame: Frame): void {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(frame));
  } catch {
    // storage is blocked: the place lasts while the window is open
  }
}

export function FloatingWindow({ title, onClose, storageKey, initial, children }: FloatingWindowProps) {
  const titleId = useId();
  const [frame, setFrame] = useState<Frame>(() => keptInside(remembered(storageKey)
    ?? { ...initial, x: window.innerWidth - initial.width - DEFAULT_EDGE_GAP, y: DEFAULT_TOP }));
  const frameNow = useLatest(frame);
  const stopGesture = useRef<(() => void) | null>(null);

  // A smaller browser window pulls the window back in.
  useEffect(() => {
    const pullIn = () => setFrame((current) => keptInside(current));
    window.addEventListener("resize", pullIn);
    return () => window.removeEventListener("resize", pullIn);
  }, []);
  useEffect(() => () => stopGesture.current?.(), []);

  /** A drag or a resize: *moved* gives the frame for the pointer's distance from where it went down; the end remembers it. */
  const startGesture = (event: ReactPointerEvent, moved: (start: Frame, dx: number, dy: number) => Frame) => {
    if (event.button !== 0) return;
    event.preventDefault();
    const start = frameNow.current;
    const [fromX, fromY] = [event.clientX, event.clientY];
    const move = (next: PointerEvent) => setFrame(keptInside(moved(start, next.clientX - fromX, next.clientY - fromY)));
    const end = () => {
      stopGesture.current?.();
      remember(storageKey, frameNow.current);
    };
    stopGesture.current = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      stopGesture.current = null;
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  };

  return (
    <div className="floating-window" role="dialog" aria-labelledby={titleId}
         style={{ left: frame.x, top: frame.y, width: frame.width, height: frame.height }}>
      <div className="floating-window-title-bar"
           onPointerDown={(event) => { if (!(event.target as Element).closest("button")) startGesture(event, (start, dx, dy) => ({ ...start, x: start.x + dx, y: start.y + dy })); }}>
        <h2 id={titleId} className="floating-window-title">{title}</h2>
        <button type="button" className="floating-window-close" aria-label={messages.closeFloatingWindow} title={messages.closeFloatingWindow} onClick={onClose}>
          <span aria-hidden="true">×</span>
        </button>
      </div>
      <div className="floating-window-body">{children}</div>
      <div className="floating-window-resize" aria-hidden="true"
           onPointerDown={(event) => startGesture(event, (start, dx, dy) => ({ ...start, width: Math.min(start.width + dx, window.innerWidth - start.x), height: Math.min(start.height + dy, window.innerHeight - start.y) }))} />
    </div>
  );
}
