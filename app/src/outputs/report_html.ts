// The pieces the project report is written with: tables, fact lists, legends, colour scales and captioned figures, as HTML text. Every
// text is escaped here, so the report's parts pass plain words.
import { escapeHtml } from "./report_charts";

/** Text to print as it is, or a cell with marks of its own (a swatch). */
export interface Html { html: string }
export type Cell = string | Html;

const printed = (cell: Cell) => (typeof cell === "string" ? escapeHtml(cell) : cell.html);

export const heading = (level: 1 | 2 | 3 | 4, content: Cell) => `<h${level}>${printed(content)}</h${level}>`;
export const paragraph = (value: string) => `<p>${escapeHtml(value)}</p>`;
export const notice = (value: string) => `<p class="notice">${escapeHtml(value)}</p>`;
export const swatch = (colour: string, name: string): Html =>
  ({ html: `<span class="swatch" style="background:${escapeHtml(colour)}"></span>${escapeHtml(name)}` });

/** A table whose first column names the row and whose other columns are numbers; *total*: the last row adds the others up. */
export function table(head: string[], rows: Cell[][], { total = false } = {}): string {
  const numeric = (column: number) => (column > 0 ? ` class="number"` : "");
  const headCells = head.map((cell, column) => `<th scope="col"${numeric(column)}>${escapeHtml(cell)}</th>`).join("");
  const bodyRows = rows.map((row, index) => {
    const cells = row.map((cell, column) => (column === 0 ? `<th scope="row">${printed(cell)}</th>` : `<td class="number">${printed(cell)}</td>`)).join("");
    return `<tr${total && index === rows.length - 1 ? ` class="total"` : ""}>${cells}</tr>`;
  }).join("");
  return `<div class="table"><table><thead><tr>${headCells}</tr></thead><tbody>${bodyRows}</tbody></table></div>`;
}

/** Names and values, one a line. */
export const facts = (rows: [string, string][]) => `<div class="table"><table class="facts"><tbody>${
  rows.map(([name, value]) => `<tr><th scope="row">${escapeHtml(name)}</th><td>${escapeHtml(value)}</td></tr>`).join("")}</tbody></table></div>`;

export const list = (items: string[]) => `<ul>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`;

/** Large figures in a row, each with what it is under it. */
export const keyFigures = (figures: [string, string][]) => `<ul class="figures">${
  figures.map(([value, name]) => `<li><strong>${escapeHtml(value)}</strong><span>${escapeHtml(name)}</span></li>`).join("")}</ul>`;

export const legend = (entries: [string, string][]) => `<ul class="legend">${entries.map(([colour, name]) => `<li>${swatch(colour, name).html}</li>`).join("")}</ul>`;

/** A colour scale: its title, the colours from low to high, and the two ends. */
export function scale(title: string, colourAt: (share: number) => string, low: string, high: string): string {
  const stops = Array.from({ length: 9 }, (_, index) => colourAt(index / 8)).join(",");
  return `<div class="scale">${escapeHtml(title)}<i style="background:linear-gradient(to right,${stops})"></i><div><span>${escapeHtml(low)}</span><span>${escapeHtml(high)}</span></div></div>`;
}

/** A drawing with its caption; nothing for an empty drawing. */
export const figure = (content: string, caption: string) => (content === "" ? "" : `<figure>${content}<figcaption>${escapeHtml(caption)}</figcaption></figure>`);

/** A picture of the 3D view with what is under it (a legend, a scale) and its caption; nothing without a picture. */
export const picture = (image: string | null, caption: string, under = "") =>
  (image === null ? "" : figure(`<img src="${escapeHtml(image)}" alt="${escapeHtml(caption)}">${under}`, caption));
