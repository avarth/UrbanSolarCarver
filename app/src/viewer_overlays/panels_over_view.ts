// How much of the 3D view's left side the panels beside it cover.
//
// The camera leaves the covered part out when it frames the model. The
// overlays along the bottom of the view keep clear of it too.

const PANELS_COVERING_VIEW = "[data-covers-view-left], .workspace-panel";
// The popover of a study's settings opens beside the panels. The camera does
// not count it, so the picture stays still when a popover opens.
const PANELS_COVERING_OVERLAYS = `${PANELS_COVERING_VIEW}, .study-popover`;

/** CSS variable with the covered width in pixels, read by overlays.css. */
export const COVERED_LEFT_VARIABLE = "--viewer-covered-left";

/**
 * Return how many pixels of the view's left side the panels lie over.
 *
 * A panel beside the view, or one that starts in its right half, covers
 * nothing.
 */
function insetOf(view: HTMLElement, selector: string): number {
  const viewRect = view.getBoundingClientRect();
  let inset = 0;
  for (const panel of document.querySelectorAll<HTMLElement>(selector)) {
    if (panel.hidden) continue;
    const rect = panel.getBoundingClientRect();
    if (rect.width === 0 || rect.bottom <= viewRect.top || rect.top >= viewRect.bottom || rect.left > viewRect.left + viewRect.width / 2) continue;
    inset = Math.max(inset, rect.right - viewRect.left);
  }
  return inset;
}

/**
 * Return how many pixels of the view's left side the camera must leave out.
 *
 * Two kinds of panel count: a floating one marked data-covers-view-left, and
 * the step panel when a narrow window lays it over the view.
 */
export function leftInsetOf(view: HTMLElement): number {
  return insetOf(view, PANELS_COVERING_VIEW);
}

/** Return the covered width for the overlays, study popovers included. */
export function overlayInsetOf(view: HTMLElement): number {
  return insetOf(view, PANELS_COVERING_OVERLAYS);
}

/**
 * Call `changed` when the panels may cover another part of the view.
 *
 * It watches the size of the view and of the panels, and the panels that open,
 * close or show. It calls at most once per frame.
 *
 * @returns The function that stops watching.
 */
export function watchPanelsCoveringView(view: HTMLElement, changed: () => void): () => void {
  let frame: number | null = null;
  const queue = () => {
    if (frame === null) frame = requestAnimationFrame(() => { frame = null; changed(); });
  };
  // The test environment (jsdom) has no ResizeObserver. Only the mutations are
  // watched there.
  const resizes = typeof ResizeObserver === "function" ? new ResizeObserver(queue) : null;
  const watched = new Set<Element>();
  const watchPanels = () => {
    for (const panel of document.querySelectorAll(PANELS_COVERING_VIEW)) {
      if (watched.has(panel)) continue;
      watched.add(panel);
      resizes?.observe(panel);
    }
  };
  resizes?.observe(view);
  watchPanels();
  const mutations = new MutationObserver(() => { watchPanels(); queue(); });
  mutations.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  return () => {
    mutations.disconnect();
    resizes?.disconnect();
    if (frame !== null) cancelAnimationFrame(frame);
  };
}
