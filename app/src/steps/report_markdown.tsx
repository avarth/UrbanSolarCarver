// The run report (run_report.md) and the project report (outputs/project_report.ts) as the page shows them: drawn as headings,
// paragraphs, bullet and numbered lists and tables, with bold, italic, code and backslash escapes inside a line. Only that subset is read; any other line is a
// paragraph of its own text. Every part is a React element, so nothing in the report is read as HTML.
import type { ReactNode } from "react";

export type ReportBlock =
  | { kind: "heading"; level: 1 | 2 | 3; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "list"; items: string[]; ordered?: true }
  | { kind: "table"; header: string[]; rows: string[][] };

const ORDERED_ITEM = /^\d+\.\s+/;
const TABLE_RULE = /^\|(\s*:?-+:?\s*\|)+\s*$/;

/** The cells of a table line "| a | b |", trimmed. */
function cellsOf(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "").split(/(?<!\\)\|/).map((cell) => cell.trim());
}

/** *markdown* as blocks: a heading per "#" line, a list per run of "- " lines, a table per run of "|" lines whose second line is a
 *  rule, a paragraph per other run of lines; blank lines end a block. */
export function reportBlocks(markdown: string): ReportBlock[] {
  const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReportBlock[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    const heading = /^(#{1,3})\s+(.*)$/.exec(line);
    if (line.trim() === "") {
      index += 1;
    } else if (heading !== null) {
      blocks.push({ kind: "heading", level: heading[1].length as 1 | 2 | 3, text: heading[2].trim() });
      index += 1;
    } else if (line.startsWith("|") && index + 1 < lines.length && TABLE_RULE.test(lines[index + 1])) {
      const header = cellsOf(line);
      const rows: string[][] = [];
      index += 2;
      while (index < lines.length && lines[index].startsWith("|")) rows.push(cellsOf(lines[index++]));
      blocks.push({ kind: "table", header, rows });
    } else if (/^[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (index < lines.length && /^[-*]\s+/.test(lines[index])) items.push(lines[index++].replace(/^[-*]\s+/, ""));
      blocks.push({ kind: "list", items });
    } else if (ORDERED_ITEM.test(line)) {
      const items: string[] = [];
      while (index < lines.length && ORDERED_ITEM.test(lines[index])) items.push(lines[index++].replace(ORDERED_ITEM, ""));
      blocks.push({ kind: "list", items, ordered: true });
    } else {
      const text: string[] = [];
      while (index < lines.length && lines[index].trim() !== "" && !/^(#{1,3}\s|[-*]\s|\d+\.\s|\|)/.test(lines[index])) text.push(lines[index++].trim());
      blocks.push({ kind: "paragraph", text: text.join(" ") });
    }
  }
  return blocks;
}

/** The marks inside a line: a backslash escape (the sign itself), `code`, **bold** and *italic*, in that order of precedence; other text as it is. */
export function inlineMarks(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const pattern = /\\([\\`*_[\]<>|])|`([^`]+)`|\*\*((?:\\.|[^*])+)\*\*|\*((?:\\.|[^*])+)\*/g;
  let last = 0;
  for (let match = pattern.exec(text); match !== null; match = pattern.exec(text)) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    const key = parts.length;
    if (match[1] !== undefined) parts.push(match[1]);
    else if (match[2] !== undefined) parts.push(<code key={key}>{match[2]}</code>);
    else if (match[3] !== undefined) parts.push(<strong key={key}>{inlineMarks(match[3])}</strong>);
    else parts.push(<em key={key}>{inlineMarks(match[4])}</em>);
    last = match.index + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

/** The report drawn from its markdown. */
export function ReportMarkdown({ markdown }: { markdown: string }) {
  return (
    <div className="run-report-body">
      {reportBlocks(markdown).map((block, index) => {
        if (block.kind === "heading") {
          const Heading = block.level === 1 ? "h3" : block.level === 2 ? "h4" : "h5";      // under the panel's own h2
          return <Heading key={index}>{inlineMarks(block.text)}</Heading>;
        }
        if (block.kind === "list") {
          const List = block.ordered ? "ol" : "ul";
          return <List key={index}>{block.items.map((item, at) => <li key={at}>{inlineMarks(item)}</li>)}</List>;
        }
        if (block.kind === "table") {
          return (
            <div key={index} className="run-report-table-scroll">
              <table>
                <thead><tr>{block.header.map((cell, at) => <th key={at} scope="col">{inlineMarks(cell)}</th>)}</tr></thead>
                <tbody>{block.rows.map((row, at) => <tr key={at}>{row.map((cell, column) => <td key={column}>{inlineMarks(cell)}</td>)}</tr>)}</tbody>
              </table>
            </div>
          );
        }
        return <p key={index}>{inlineMarks(block.text)}</p>;
      })}
    </div>
  );
}
