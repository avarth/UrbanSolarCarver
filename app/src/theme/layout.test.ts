// @vitest-environment node
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

/** The declarations of the rule whose selector is exactly *selector* in *css*. */
function ruleOf(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`(?:^|})\\s*${escaped}\\s*{([^}]*)}`, "m"));
  if (match === null) throw new Error(`no rule ${selector}`);
  return match[1];
}

// A scrolling panel that is not positioned lets an absolutely placed element inside it (a table kept for screen readers, the hidden
// radio of a choice drawn as buttons) take the workspace as its containing block: it is not clipped by the panel and, scrolled below
// the window, it makes the whole page taller, with a grey band under the app once the page scrolls.
test.each([
  ["src/theme/panels.css", ".step-list"],
  ["src/inspect/inspect.css", ".files-panel-body"],
])("the scrolling panel %s %s is positioned, so what is placed absolutely inside it stays inside it", (file, selector) => {
  const rule = ruleOf(readFileSync(file, "utf8"), selector);
  expect(rule).toMatch(/overflow-y:\s*auto/);
  expect(rule).toMatch(/position:\s*relative/);
});
