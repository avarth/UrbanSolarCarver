// The project report as a Word file, made from its HTML document (project_report.ts), so the two have the same text, tables and
// figures. Headings, captions and tables are Word's own; the charts, which are drawings in the HTML, are pictures. Written here in
// the few parts of the format the report needs, without a library.
import { messages } from "../messages";
import { escapeHtml } from "./report_charts";
import { zipOf, type PackedFile } from "./zip_store";

/** Draws an SVG drawing as a PNG picture of *width* by *height* pixels. */
export type DrawPicture = (svg: string, width: number, height: number) => Promise<Uint8Array>;

const TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>`;
const OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006", PACKAGE = "http://schemas.openxmlformats.org/package/2006";
const WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main", DRAWING = "http://schemas.openxmlformats.org/drawingml/2006";
// Lengths: an inch is 1440 twips (text) and 914400 EMU (pictures). An A4 page with margins of 2 cm
const PAGE_TWIPS = { width: 11906, height: 16838, margin: 1134 };
const EMU_PER_TWIP = 635, TEXT_WIDTH = (PAGE_TWIPS.width - 2 * PAGE_TWIPS.margin) * EMU_PER_TWIP;
const MAX_PICTURE_HEIGHT = 0.62 * TEXT_WIDTH;
const EMU_PER_PIXEL = 9525;          // at 96 pixels per inch
const PIXELS_PER_UNIT = 2.5;         // how finely a drawing is drawn
const SHORT_TABLE = 16;              // rows
const COLUMN_GAP = 0.04;             // between two drawings beside each other, as a share of the width
// A drawing read apart from the document has none of its styles
const DRAWING_STYLE = `<style>text{fill:#1f2a30;font:13px "Segoe UI",system-ui,sans-serif}text.muted{fill:#5e6b72;font-size:12px}text.strong{font-weight:600}</style>`;

// Control characters are not allowed in XML, also escaped
// eslint-disable-next-line no-control-regex
const xmlText = (value: string) => escapeHtml(value.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, ""));

const spacing = (before: number, after: number) => `<w:spacing w:before="${before}" w:after="${after}"/>`;

interface RunLook { bold?: boolean; colour?: string; size?: number }

const run = (value: string, { bold = false, colour, size }: RunLook = {}) =>
  `<w:r><w:rPr>${bold ? "<w:b/>" : ""}${colour === undefined ? "" : `<w:color w:val="${colour}"/>`}${size === undefined ? "" : `<w:sz w:val="${size}"/>`}</w:rPr><w:t xml:space="preserve">${xmlText(value)}</w:t></w:r>`;
const paragraph = (content: string, style = "", properties = "") =>
  `<w:p><w:pPr>${style === "" ? "" : `<w:pStyle w:val="${style}"/>`}${properties}</w:pPr>${content}</w:p>`;

/** "#8080e0" or "rgb(128, 128, 224)" as "8080E0". */
export function hexColour(colour: string): string {
  const parts = colour.match(/\d+/g);
  return (colour.startsWith("rgb") && parts !== null ? parts.slice(0, 3).map((part) => Number(part).toString(16).padStart(2, "0")).join("") : colour.replace("#", "")).toUpperCase();
}

/** The colored square of a legend's entry; a white one has an outline alone. */
function swatchRun(swatch: HTMLElement): string {
  const colour = hexColour(swatch.style.background || swatch.style.backgroundColor);
  return colour === "FFFFFF" ? run("\u25a1 ", { colour: "5E6B72" }) : run("\u25a0 ", { colour });
}

/** The text of *node* as runs: bold where it is strong, with its swatches. */
function runsOf(node: Node, look: RunLook = {}): string {
  return [...node.childNodes].map((child) => {
    if (child.nodeType === 3) return child.textContent === "" ? "" : run(child.textContent!, look);
    if (!(child instanceof Element)) return "";
    if (child.classList.contains("swatch")) return swatchRun(child as HTMLElement);
    return runsOf(child, child.localName === "strong" ? { ...look, bold: true } : look);
  }).join("");
}

class WordBody {
  readonly pictures: PackedFile[] = [];
  private count = 0;
  private readonly draw: DrawPicture;
  constructor(draw: DrawPicture) { this.draw = draw; }

  private inline(bytes: Uint8Array, kind: "png" | "jpeg", name: string, width: number, height: number): string {
    const number = ++this.count;
    this.pictures.push({ name: `word/media/image${number}.${kind}`, bytes });
    const size = `cx="${Math.round(width)}" cy="${Math.round(height)}"`;
    return `<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent ${size}/><wp:docPr id="${number}" name="Picture ${number}" descr="${xmlText(name)}"/>`
      + `<a:graphic><a:graphicData uri="${DRAWING}/picture"><pic:pic><pic:nvPicPr><pic:cNvPr id="${number}" name="Picture ${number}"/><pic:cNvPicPr/></pic:nvPicPr>`
      + `<pic:blipFill><a:blip r:embed="picture${number}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>`
      + `<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext ${size}/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>`;
  }

  private async image(image: HTMLImageElement, available: number): Promise<string> {
    const [, kind, data] = /^data:image\/(png|jpeg);base64,(.*)$/.exec(image.getAttribute("src") ?? "") ?? [];
    if (data === undefined) return "";
    const ratio = Number(image.getAttribute("height")) / Number(image.getAttribute("width")), width = Math.min(available, MAX_PICTURE_HEIGHT / ratio);
    return this.inline(Uint8Array.from(atob(data), (letter) => letter.charCodeAt(0)), kind as "png" | "jpeg", image.alt, width, width * ratio);
  }

  private async drawing(svg: Element, available: number, fixedHeight?: number): Promise<string> {
    const [, , width, height] = svg.getAttribute("viewBox")!.split(" ").map(Number);
    const copy = svg.cloneNode(true) as Element;
    copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    copy.setAttribute("width", String(width));
    copy.setAttribute("height", String(height));
    copy.removeAttribute("style");
    copy.insertAdjacentHTML("afterbegin", DRAWING_STYLE);
    const shownWidth = Math.min(available, width * EMU_PER_PIXEL), shownHeight = fixedHeight ?? (shownWidth * height) / width;
    const bytes = await this.draw(new XMLSerializer().serializeToString(copy), Math.round(width * PIXELS_PER_UNIT), Math.round(height * PIXELS_PER_UNIT));
    return this.inline(bytes, "png", svg.getAttribute("aria-label") ?? "", shownWidth, shownHeight);
  }

  /** A colour scale on one line: its title, then its colours between its two ends; in half the width the title has a line of its own. */
  private async scale(element: Element, available: number): Promise<string> {
    const title = element.querySelector("b")!.textContent!, [low, high] = [...element.querySelectorAll("span")].map((end) => end.textContent!);
    const strip = await this.drawing(element.querySelector("svg")!, Math.min(available * 0.4, 1_500_000), 95_000);
    const isNarrow = available < TEXT_WIDTH / 2;
    const above = isNarrow && title !== "" ? paragraph(run(title, { size: 18 }), "", `<w:keepNext/>${spacing(0, 40)}`) : "";
    return above + paragraph(`${title === "" || isNarrow ? "" : run(`${title}:  `, { size: 18 })}${run(`${low}  `, { size: 18 })}${strip}${run(`  ${high}`, { size: 18 })}`, "", "<w:keepNext/>");
  }

  private table(table: HTMLTableElement): string {
    const columns = Math.max(...[...table.rows].map((row) => row.cells.length)), isFacts = table.classList.contains("facts");
    // A short table stays on one page; of a long one, the head stays with the first row
    const together = table.rows.length <= SHORT_TABLE ? table.rows.length - 1 : 2;
    const rows = [...table.rows].map((row, index) => {
      const isHead = row.parentElement!.localName === "thead", isTotal = row.classList.contains("total");
      const cells = [...row.cells].map((cell) => {
        const isName = cell.localName === "th", right = cell.classList.contains("number");
        const look: RunLook = isHead || (isFacts && isName) ? { bold: isHead, colour: "5E6B72" } : { bold: isName || isTotal };
        const border = isHead || isTotal ? `<w:tcBorders><w:${isHead ? "bottom" : "top"} w:val="single" w:sz="6" w:color="5E6B72"/></w:tcBorders>` : "";
        return `<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/>${border}</w:tcPr>${paragraph(runsOf(cell, look), "TableText", `${index < together ? "<w:keepNext/>" : ""}${right ? `<w:jc w:val="right"/>` : ""}`)}</w:tc>`;
      }).join("");
      return `<w:tr><w:trPr><w:cantSplit/>${isHead ? "<w:tblHeader/>" : ""}</w:trPr>${cells}</w:tr>`;
    }).join("");
    const caption = table.caption === null ? "" : paragraph(runsOf(table.caption), "Caption", "<w:keepNext/>");
    return `${caption}<w:tbl><w:tblPr><w:tblW w:w="${isFacts ? 0 : 5000}" w:type="${isFacts ? "auto" : "pct"}"/><w:tblBorders><w:bottom w:val="single" w:sz="4" w:color="E6EAEA"/><w:insideH w:val="single" w:sz="4" w:color="E6EAEA"/></w:tblBorders>`
      + `<w:tblCellMar><w:left w:w="0" w:type="dxa"/><w:right w:w="140" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>${"<w:gridCol/>".repeat(columns)}</w:tblGrid>${rows}</w:tbl>${paragraph("", "TableEnd")}`;
  }

  /** The parts of *element* two a row, in a table without lines. */
  private async sideBySide(element: Element, available: number): Promise<string> {
    const cells = await this.each([...element.children], (part) => this.blocks(part, available * (0.5 - COLUMN_GAP)));
    const half = Math.round(TEXT_WIDTH / EMU_PER_TWIP / 2);
    const rows = Array.from({ length: Math.ceil(cells.length / 2) }, (_, row) => `<w:tr><w:trPr><w:cantSplit/></w:trPr>${[0, 1].map((column) =>
      `<w:tc><w:tcPr><w:tcW w:w="${half}" w:type="dxa"/></w:tcPr>${cells[2 * row + column] || paragraph("")}</w:tc>`).join("")}</w:tr>`).join("");
    return `<w:tbl><w:tblPr><w:tblW w:w="${2 * half}" w:type="dxa"/><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid><w:gridCol w:w="${half}"/><w:gridCol w:w="${half}"/></w:tblGrid>${rows}</w:tbl>`;
  }

  /** One after the other, so that the pictures are numbered, and drawn, in order. */
  private async each<T>(items: T[], write: (item: T) => Promise<string>): Promise<string[]> {
    const written: string[] = [];
    for (const item of items) written.push(await write(item));
    return written;
  }

  private bookmarked(element: Element): string {
    if (element.id === "") return runsOf(element);
    const number = element.id.replace(/\D/g, "");
    return `<w:bookmarkStart w:id="${number}" w:name="${element.id}"/>${runsOf(element)}<w:bookmarkEnd w:id="${number}"/>`;
  }

  /** The children of *parent*, each as paragraphs, tables and pictures; text between them is a paragraph of its own. */
  async blocks(parent: Element, available = TEXT_WIDTH): Promise<string> {
    const loose = [...parent.children].some((child) => child.localName === "strong" || child.localName === "span");
    const names = loose ? paragraph([...parent.children].filter((child) => /^(strong|span)$/.test(child.localName)).map((child) =>
      `${child.localName === "strong" ? run(child.textContent!, { bold: true }) : run(`  ${child.textContent!}`, { colour: "5E6B72" })}`).join("")) : "";
    const written = await this.each([...parent.children], (child) => this.block(child, available));
    // The title of a drawing is above it, the name of a picture below
    return parent.firstElementChild?.localName === "strong" ? names + written.join("") : written.join("") + names;
  }

  private async block(element: Element, available: number): Promise<string> {
    const is = (name: string) => element.classList.contains(name);
    switch (element.localName) {
      case "h1": return paragraph(runsOf(element), "Title");
      case "h2": return paragraph(this.bookmarked(element), "Heading1", is("front") ? `<w:pageBreakBefore w:val="0"/>` : "");
      case "h3": return paragraph(this.bookmarked(element), "Heading2");
      case "h4": return paragraph(runsOf(element), "Heading3");
      case "p": return paragraph(runsOf(element), is("notice") ? "Notice" : is("about") ? "About" : "");
      case "figcaption": return paragraph(runsOf(element), "Caption", `<w:spacing w:after="240"/>`);
      case "img": return paragraph(await this.image(element as HTMLImageElement, available), "", "<w:keepNext/>");
      case "svg": return paragraph(await this.drawing(element, available), "", "<w:keepNext/>");
      case "table": return this.table(element as HTMLTableElement);
      case "nav": return [...element.querySelectorAll("li")].map((entry) => paragraph(
        `<w:hyperlink w:anchor="${entry.querySelector("a")!.getAttribute("href")!.slice(1)}">${run(entry.textContent!, { bold: entry.className === "level-2" })}</w:hyperlink>`,
        "Contents", entry.className === "level-3" ? `<w:ind w:left="284"/>` : "")).join("");
      case "ul": return is("figures")
        ? [...element.children].map((each) => paragraph(`${run(each.querySelector("strong")!.textContent!, { bold: true, size: 32 })}${run(`   ${each.querySelector("span")!.textContent!}`, { colour: "5E6B72" })}`)).join("")
        : paragraph([...element.children].map((each) => runsOf(each, { size: 18 })).join(run("     ")), "", "<w:keepNext/>");
      case "strong": case "span": return "";          // written by blocks, on one line
      case "div": return is("scale") ? this.scale(element, available) : is("pair") || is("grid") ? this.sideBySide(element, available) : this.blocks(element, available);
      default: return this.blocks(element, available);
    }
  }
}

const style = (id: string, name: string, paragraphLook: string, runLook: string, next = "Normal") =>
  `<w:style w:type="paragraph" w:styleId="${id}"><w:name w:val="${name}"/><w:basedOn w:val="Normal"/><w:next w:val="${next}"/><w:qFormat/><w:pPr>${paragraphLook}</w:pPr><w:rPr>${runLook}</w:rPr></w:style>`;
const STYLES = `${XML}<w:styles xmlns:w="${WORD}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Segoe UI" w:hAnsi="Segoe UI" w:eastAsia="Segoe UI" w:cs="Segoe UI"/><w:color w:val="1F2A30"/><w:sz w:val="20"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>`
  + `<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>`
  + `<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>`
  + style("Title", "Title", spacing(0, 60), `<w:b/><w:sz w:val="44"/>`)
  + style("Heading1", "heading 1", `<w:keepNext/><w:pageBreakBefore/><w:pBdr><w:bottom w:val="single" w:sz="8" w:space="4" w:color="2F5D7C"/></w:pBdr>${spacing(240, 160)}<w:outlineLvl w:val="0"/>`, `<w:b/><w:sz w:val="30"/>`)
  + style("Heading2", "heading 2", `<w:keepNext/>${spacing(320, 100)}<w:outlineLvl w:val="1"/>`, `<w:b/><w:sz w:val="24"/>`)
  + style("Heading3", "heading 3", `<w:keepNext/>${spacing(220, 80)}<w:outlineLvl w:val="2"/>`, `<w:b/><w:sz w:val="20"/>`)
  + style("Caption", "caption", spacing(60, 80), `<w:color w:val="5E6B72"/><w:sz w:val="18"/>`)
  + style("About", "About", spacing(0, 200), `<w:color w:val="5E6B72"/>`)
  + style("Contents", "Contents entry", spacing(0, 30), "")
  + style("TableText", "Table text", spacing(40, 40), `<w:sz w:val="18"/>`, "TableText")
  + style("TableEnd", "Table end", `<w:spacing w:before="0" w:after="120" w:line="120" w:lineRule="exact"/>`, `<w:sz w:val="8"/>`)
  + style("Notice", "Notice", `<w:pBdr><w:left w:val="single" w:sz="18" w:space="6" w:color="8A5A00"/></w:pBdr><w:shd w:val="clear" w:color="auto" w:fill="FBF4E4"/>`, "")
  + `</w:styles>`;

const field = (name: string) => `<w:fldSimple w:instr=" ${name} "><w:r><w:t>1</w:t></w:r></w:fldSimple>`;

/** The project's name and the page number at the foot of every page. */
function footerOf(name: string): string {
  const [before, between] = messages.report.pageParts, right = PAGE_TWIPS.width - 2 * PAGE_TWIPS.margin;
  return `${XML}<w:ftr xmlns:w="${WORD}">${paragraph(`${run(name)}<w:r><w:tab/></w:r>${run(before)}${field("PAGE")}${run(between)}${field("NUMPAGES")}`, "Caption", `<w:tabs><w:tab w:val="right" w:pos="${right}"/></w:tabs>`)}</w:ftr>`;
}

const relation = (id: string, kind: string, target: string) => `<Relationship Id="${id}" Type="${OFFICE}/relationships/${kind}" Target="${target}"/>`;
const relations = (each: string[]) => `${XML}<Relationships xmlns="${PACKAGE}/relationships">${each.join("")}</Relationships>`;

/** *html*, a project report, as a Word file. */
export async function reportDocx(html: string, draw: DrawPicture = drawPng): Promise<Blob> {
  const report = new DOMParser().parseFromString(html, "text/html");
  const body = new WordBody(draw), name = report.querySelector("h1")!.textContent!;
  const content = await body.blocks(report.querySelector("main")!);
  const { width, height, margin } = PAGE_TWIPS;
  const bytes = (text: string) => new TextEncoder().encode(text);
  const files: [string, string][] = [
    ["[Content_Types].xml", `${XML}<Types xmlns="${PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>`
      + `<Default Extension="png" ContentType="image/png"/><Default Extension="jpeg" ContentType="image/jpeg"/><Override PartName="/word/document.xml" ContentType="${TYPE}.main+xml"/>`
      + ["styles", "footer"].map((part) => `<Override PartName="/word/${part}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.${part}+xml"/>`).join("") + `</Types>`],
    ["_rels/.rels", relations([relation("document", "officeDocument", "word/document.xml")])],
    ["word/document.xml", `${XML}<w:document xmlns:w="${WORD}" xmlns:r="${OFFICE}/relationships" xmlns:wp="${DRAWING}/wordprocessingDrawing" xmlns:a="${DRAWING}/main" xmlns:pic="${DRAWING}/picture"><w:body>${content}`
      + `<w:sectPr><w:footerReference w:type="default" r:id="footer"/><w:pgSz w:w="${width}" w:h="${height}"/><w:pgMar w:top="${margin}" w:right="${margin}" w:bottom="${margin}" w:left="${margin}" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr></w:body></w:document>`],
    ["word/_rels/document.xml.rels", relations([relation("styles", "styles", "styles.xml"), relation("footer", "footer", "footer.xml"),
      ...body.pictures.map((picture, index) => relation(`picture${index + 1}`, "image", picture.name.replace("word/", "")))])],
    ["word/styles.xml", STYLES],
    ["word/footer.xml", footerOf(name)],
  ];
  return zipOf([...files.map(([file, text]) => ({ name: file, bytes: bytes(text) })), ...body.pictures], TYPE);
}

async function drawPng(svg: string, width: number, height: number): Promise<Uint8Array> {
  const image = new Image(), canvas = document.createElement("canvas");
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await image.decode();
  canvas.width = width;
  canvas.height = height;
  canvas.getContext("2d")!.drawImage(image, 0, 0, width, height);
  const blob = await new Promise<Blob | null>((resolve) => { canvas.toBlob(resolve, "image/png"); });
  if (blob === null) throw new Error("The drawing could not be drawn.");
  return new Uint8Array(await blob.arrayBuffer());
}
