// The About dialog (what the software does, its links, its author, how to cite it, its licence and the running version and device)
// and the ? menu of the top bar that opens it, the documentation and the issue page.
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ABOUT, AboutDialog, CITATION_TEXT } from "./AboutDialog";
import { HelpMenu } from "./HelpMenu";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  vi.restoreAllMocks();
});

const dialog = () => rendered!.container.querySelector<HTMLElement>('[role="dialog"]')!;
const linkTo = (href: string) => [...dialog().querySelectorAll<HTMLAnchorElement>("a")].find((link) => link.href === href);

test("About shows the app's symbol beside its name, says what the software does and names its author, affiliation and email", () => {
  rendered = renderForTest(<AboutDialog version="1.4.0" device="RTX 4070" onClose={() => {}} />);
  const text = dialog().textContent!;
  expect(dialog().querySelector("h2")!.textContent).toBe("Urban Solar Carver");
  expect(dialog().querySelector(".project-dialog-title-symbol img")).not.toBeNull();
  expect(text).toContain("Generates the maximum developable volume under multiple environmental performance criteria.");
  expect(text).toContain("Aristotelis Vartholomaios");
  expect(text).toContain("University of Thessaly");
  expect(linkTo("mailto:avartholomaios@uth.gr")?.textContent).toBe("avartholomaios@uth.gr");
});

test("About links the documentation, GitHub, Zenodo, the issues, the licence, the article's DOI and the ORCID, each in a new tab", () => {
  rendered = renderForTest(<AboutDialog version="1.4.0" device="RTX 4070" onClose={() => {}} />);
  for (const href of [ABOUT.links.docs, ABOUT.links.repository, ABOUT.links.issues, ABOUT.links.license,
                      ABOUT.citation.paper_doi_url, ABOUT.citation.software_doi_url, ABOUT.author.orcid]) {
    const link = linkTo(href);
    expect(link, href).toBeDefined();
    expect(link!.target).toBe("_blank");
    expect(link!.rel).toBe("noopener noreferrer");
  }
});

test("About gives the version under the name and the device in its foot", () => {
  rendered = renderForTest(<AboutDialog version="1.4.0" device="RTX 4070" onClose={() => {}} />);
  expect(dialog().querySelector(".about-version")!.textContent).toBe("Version 1.4.0");
  expect(dialog().querySelector(".about-foot")!.textContent).toContain("Running on RTX 4070");
});

test("the links to the documentation, GitHub, Zenodo and the issues are buttons with their names, in that order", () => {
  rendered = renderForTest(<AboutDialog version="1.4.0" device={null} onClose={() => {}} />);
  const buttons = [...dialog().querySelectorAll<HTMLAnchorElement>(".about-links a")];
  expect(buttons.map((link) => link.textContent)).toEqual(["Documentation", "GitHub", "Zenodo", "Report an issue"]);
  expect(buttons.map((link) => link.href)).toEqual([ABOUT.links.docs, ABOUT.links.repository, ABOUT.citation.software_doi_url, ABOUT.links.issues]);
  expect(buttons.every((link) => link.querySelector("svg") !== null)).toBe(true);
});

test("the article is the citation; Copy citation puts it with its DOI on the clipboard and says Copied", async () => {
  const writeText = vi.fn(async () => {});
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  rendered = renderForTest(<AboutDialog version="1.4.0" device={null} onClose={() => {}} />);
  expect(dialog().querySelector(".about-citation")!.textContent).toContain(ABOUT.citation.paper);
  expect(dialog().textContent).not.toContain("all versions");
  const copy = [...dialog().querySelectorAll("button")].find((button) => button.textContent === "Copy citation")!;
  await act(async () => click(copy));
  expect(writeText).toHaveBeenCalledExactlyOnceWith(CITATION_TEXT);
  expect(CITATION_TEXT).toContain(ABOUT.citation.paper_doi_url);
  expect(copy.textContent).toBe("Copied");
});

test("before the service answers, About leaves out the version and the device", () => {
  rendered = renderForTest(<AboutDialog version={null} device={null} onClose={() => {}} />);
  expect(dialog().textContent).not.toContain("Version");
});

test("the × closes About", () => {
  const onClose = vi.fn();
  rendered = renderForTest(<AboutDialog version="1.4.0" device={null} onClose={onClose} />);
  click(dialog().querySelector<HTMLButtonElement>(".project-dialog-close")!);
  expect(onClose).toHaveBeenCalledOnce();
});

const helpButton = () => rendered!.container.querySelector<HTMLButtonElement>(".action-menu-button")!;
const menuItem = (label: string) => [...rendered!.container.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((item) => item.textContent === label)!;

test("the ? menu holds Documentation, Report an issue and About, in that order", () => {
  rendered = renderForTest(<HelpMenu onShowAbout={() => {}} />);
  expect(helpButton().getAttribute("aria-label")).toBe("Help");
  expect(helpButton().querySelector("svg")).not.toBeNull();
  click(helpButton());
  expect([...rendered.container.querySelectorAll('[role="menuitem"]')].map((item) => item.textContent))
    .toEqual(["Documentation", "Report an issue", "About Urban Solar Carver"]);
});

test("Documentation and Report an issue open their pages in a new tab; About asks for the dialog", () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const onShowAbout = vi.fn();
  rendered = renderForTest(<HelpMenu onShowAbout={onShowAbout} />);
  click(helpButton());
  click(menuItem("Documentation"));
  expect(open).toHaveBeenLastCalledWith(ABOUT.links.docs, "_blank", "noopener,noreferrer");
  click(helpButton());
  click(menuItem("Report an issue"));
  expect(open).toHaveBeenLastCalledWith(ABOUT.links.issues, "_blank", "noopener,noreferrer");
  click(helpButton());
  click(menuItem("About Urban Solar Carver"));
  expect(onShowAbout).toHaveBeenCalledOnce();
});
