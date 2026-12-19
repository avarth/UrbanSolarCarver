import { expect, test } from "vitest";
import { facts, figure, frontHeading, heading, keyFigures, legend, pair, picture, pictureGrid, scale, swatch, table, withContents } from "./report_html";
import { hexColour, reportDocx } from "./report_docx";
import { crc32, zipOf } from "./zip_store";

const PNG = Uint8Array.from([1, 2, 3]);
const drawn: string[] = [];
const draw = async (svg: string) => { drawn.push(svg); return PNG; };
const PICTURE = "data:image/jpeg;base64,AAEC";

/** The files of a stored ZIP, read from its local headers. */
async function unpacked(zip: Blob): Promise<Map<string, Uint8Array>> {
  const reader = new FileReader();
  const read = new Promise((resolve) => { reader.onload = resolve; });
  reader.readAsArrayBuffer(zip);
  await read;
  const bytes = new Uint8Array(reader.result as ArrayBuffer), view = new DataView(bytes.buffer), files = new Map<string, Uint8Array>();
  for (let at = 0; view.getUint32(at, true) === 0x04034b50;) {
    const size = view.getUint32(at + 18, true), nameEnd = at + 30 + view.getUint16(at + 26, true);
    files.set(new TextDecoder().decode(bytes.subarray(at + 30, nameEnd)), bytes.subarray(nameEnd, nameEnd + size));
    at = nameEnd + size;
  }
  return files;
}

async function wordOf(content: string) {
  const { html, contents } = withContents(content);
  const files = await unpacked(await reportDocx(`<html><body><main><h1>A &amp; B</h1>${frontHeading("Contents")}${contents}${html}</main></body></html>`, draw));
  const xml = (name: string) => new DOMParser().parseFromString(new TextDecoder().decode(files.get(name)), "application/xml");
  return { files, xml, document: xml("word/document.xml"), raw: new TextDecoder().decode(files.get("word/document.xml")) };
}

test("the checksum of a ZIP file is the standard one, and a file of it is stored as it is", async () => {
  expect(crc32(new TextEncoder().encode("123456789"))).toBe(0xcbf43926);
  expect((await unpacked(zipOf([{ name: "a.txt", bytes: PNG }], "application/zip"))).get("a.txt")).toEqual(PNG);
});

test("every part of the report is in the Word file, in well-formed XML, with its pictures in order", async () => {
  drawn.length = 0;
  const { files, xml, document, raw } = await wordOf([
    heading(2, "Input data"), heading(3, swatch("#8080e0", "Sea <1>")), keyFigures([["10 m³", "Maximum volume"]]), facts([["Terrain", "None"]]), legend([["#ffffff", "Envelope"]]),
    table(["Name", "Area"], [["A", "1"], ["All", "2"]], { total: true, caption: "Table 1. Areas." }),
    picture(PICTURE, "Figure 1. Site.", scale("Sun hours, h", () => "#123456", "0", "12")),
    figure(pair([{ title: "Mean", drawing: `<svg viewBox="0 0 100 50"><text x="1" y="2">N</text></svg>` }]), "Figure 2. By orientation."),
    figure(pictureGrid([{ image: PICTURE, name: "roofs", note: "100 m²" }]), "Figure 3. Sets."),
  ].join(""));
  for (const name of files.keys()) if (/\.(xml|rels)$/.test(name)) expect(xml(name).querySelector("parsererror"), name).toBeNull();
  const text = document.documentElement.textContent!;
  for (const words of ["A & B", "Sea <1>", "10 m³", "Maximum volume", "TerrainNone", "Table 1. Areas.", "Figure 1. Site.", "Sun hours, h", "Mean", "Figure 2. By orientation.", "roofs", "100 m²"]) expect(text).toContain(words);
  expect([...files.keys()].filter((name) => name.includes("media"))).toEqual(["image1.jpeg", "image2.png", "image3.png", "image4.jpeg"].map((name) => `word/media/${name}`));
  expect(files.get("word/media/image1.jpeg")).toEqual(Uint8Array.from([0, 1, 2]));
  expect(drawn[1]).toContain('xmlns="http://www.w3.org/2000/svg"');
  // The contents lead to the headings; the first pages' headings do not start a page
  expect(raw).toContain(`<w:hyperlink w:anchor="section-1">`);
  expect(raw).toContain(`w:name="section-1"`);
  expect(raw.match(/<w:pageBreakBefore w:val="0"\/>/g)).toHaveLength(1);
  expect(raw).toContain("<w:tblHeader/>");
  expect(new TextDecoder().decode(files.get("word/footer.xml"))).toContain("NUMPAGES");
});

test("a color is written as Word reads it", () => {
  expect([hexColour("rgb(128, 128, 224)"), hexColour("#2f5d7c")]).toEqual(["8080E0", "2F5D7C"]);
});
