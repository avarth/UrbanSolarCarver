// The style sheet of the project report, inside the document so that the one file reads the same in the app, in a browser and printed.
// Always light: a report is read and printed on white.
import { messages } from "../messages";

// A name as a string of the style sheet: every letter but plain ones by its code
const inStyle = (value: string) => `"${[...value].map((letter) => (/[A-Za-z0-9 ]/.test(letter) ? letter : `\\${letter.codePointAt(0)!.toString(16)} `)).join("")}"`;

/** The style of the pages when printed: the project's name and the page number at the foot of each (Chrome and Edge from version 131 on),
 *  and nothing at the top, where the browser would print the date and the title again. */
export function pageStyle(projectName: string): string {
  const [before, between] = messages.report.pageParts;
  return `@page { size: A4; margin: 16mm 14mm 18mm; font: 8.5pt "Segoe UI", system-ui, sans-serif; color: #5e6b72;
  @bottom-left { content: ${inStyle(projectName)}; } @bottom-right { content: "${before}" counter(page) "${between}" counter(pages); }
  @top-left { content: " "; } @top-center { content: " "; } @top-right { content: " "; } }`;
}

export const REPORT_STYLE = `
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #fff; color: #1f2a30; font: 15px/1.55 "Atkinson Hyperlegible Next", "Segoe UI", system-ui, sans-serif; }
main { max-width: 860px; margin: 0 auto; padding: 40px 32px 64px; }
h1 { margin: 0; font-size: 32px; line-height: 1.2; }
h2 { margin: 48px 0 14px; padding-bottom: 6px; border-bottom: 2px solid #2f5d7c; font-size: 22px; line-height: 1.3; }
h3 { margin: 34px 0 10px; font-size: 17px; }
h4 { margin: 22px 0 6px; font-size: 15px; }
p { margin: 0 0 12px; max-width: 72ch; }
.about { margin-top: 6px; color: #5e6b72; }
.notice { display: table; padding: 4px 10px; border-left: 3px solid #8a5a00; background: #fbf4e4; }
.figures { display: flex; flex-wrap: wrap; gap: 12px 40px; margin: 22px 0 20px; padding: 0; list-style: none; }
.figures strong { display: block; font-size: 26px; line-height: 1.2; }
.figures span { color: #5e6b72; }
figure { margin: 18px 0 24px; break-inside: avoid; }
figure img { display: block; width: 100%; height: auto; border: 1px solid #d5dbdb; }
figcaption { margin-top: 6px; color: #5e6b72; font-size: 13.5px; }
svg { display: block; width: 100%; height: auto; }
svg text { fill: #1f2a30; font-size: 13px; }
svg text.muted { fill: #5e6b72; font-size: 12px; }
svg text.strong { font-weight: 600; }
.table { overflow-x: auto; margin: 0 0 18px; break-inside: avoid; }
table { width: 100%; border-collapse: collapse; font-size: 14px; font-variant-numeric: tabular-nums; }
caption { padding: 0 0 6px; text-align: left; color: #5e6b72; font-size: 13.5px; }
th, td { padding: 6px 14px 6px 0; text-align: left; vertical-align: top; border-bottom: 1px solid #e6eaea; }
thead th { border-bottom: 1px solid #5e6b72; color: #5e6b72; font-weight: 600; vertical-align: bottom; }
tbody th { font-weight: 600; }
th.number, td.number { padding-right: 0; padding-left: 14px; text-align: right; }
td.number { white-space: nowrap; }
tr.total th, tr.total td { border-top: 1px solid #5e6b72; font-weight: 600; }
.facts { width: auto; min-width: 55%; }
.facts th { width: 1%; padding-right: 28px; color: #5e6b72; font-weight: 400; white-space: nowrap; }
.beside { display: flex; flex-wrap: wrap; gap: 8px 36px; align-items: flex-start; }
.beside > .table { flex: 1 1 380px; }
.beside > figure { flex: 0 1 260px; margin: 0 0 16px; }
.pair { display: flex; flex-wrap: wrap; gap: 12px 40px; }
.pair > div { flex: 1 1 280px; }
.pair strong { font-size: 14px; }
.pair svg { margin: 0 auto; }
figure:has(.grid) { break-inside: auto; }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 18px; font-size: 14px; }
.grid > div { break-inside: avoid; }
.grid img { margin-bottom: 5px; }
.grid span { color: #5e6b72; }
h2.front { margin-top: 30px; border-bottom-width: 1px; font-size: 18px; }
.contents { margin: 0 0 8px; padding: 0; list-style: none; columns: 2; column-gap: 40px; font-size: 14px; }
.contents li { break-inside: avoid; padding: 2px 0; }
.contents .level-2 { font-weight: 600; break-after: avoid; }
.contents .level-3 { padding-left: 16px; }
.contents a { color: inherit; text-decoration: none; }
.contents a:hover { text-decoration: underline; }
.legend { display: flex; flex-wrap: wrap; gap: 4px 18px; margin: 0 0 8px; padding: 0; list-style: none; font-size: 13.5px; }
img + .legend, svg + .legend { margin: 8px 0 0; }
.swatch { display: inline-block; width: 11px; height: 11px; margin-right: 7px; border-radius: 2px; box-shadow: inset 0 0 0 1px rgb(0 0 0 / 0.18); }
.scales { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 4px 28px; margin-bottom: 14px; }
.scale { max-width: 340px; margin-top: 8px; font-size: 13px; }
.scale b { font-weight: 400; }
.scale svg { height: 10px; margin: 3px 0; }
.scale div { display: flex; justify-content: space-between; }
@media print {
  body { font-size: 10pt; }
  main { max-width: none; padding: 0; }
  h2 { margin-top: 0; break-before: page; }
  h2.front { margin-top: 18px; break-before: auto; }
  h2, h3, h4, caption, .notice { break-after: avoid; }
  thead { display: table-header-group; }
  tr, .scale, .figures li { break-inside: avoid; }
  p { orphans: 3; widows: 3; }
  figure img { width: auto; max-width: 100%; max-height: 98mm; }
  * { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
}
`;
