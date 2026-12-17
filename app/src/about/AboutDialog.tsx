// The About dialog, opened from the ? menu of the top bar and from About in the start screen's footer: what the software does,
// its documentation, source code and issues, its author, how to cite it, its licence and the libraries it is built on, and the
// version and device of this copy, to quote in an issue. The author, links and DOIs are in about.json, which
// tests/test_about_metadata.py holds to CITATION.cff and pyproject.toml. Every link opens in a new tab: the app stays open.
import type { ReactNode } from "react";
import { DialogFrame } from "../common/dialogs";
import { listedWithAnd, messages } from "../messages";
import about from "./about.json";
import "./about.css";

export const ABOUT = about;

function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
}

export function AboutDialog({ version, device, onClose }: {
  /** The service's version; null before the service has answered. */
  version: string | null;
  /** The GPU's name, or why the CPU is used; null while the GPU warms up or before the service has answered. */
  device: string | null;
  onClose: () => void;
}) {
  const { author, links, citation } = ABOUT;
  return (
    <DialogFrame title={messages.aboutProduct} busy={false} onClose={onClose} closeLabel={messages.closeAbout} className="about-dialog">
      <p className="about-purpose">{messages.aboutPurpose}</p>
      <ul className="about-links">
        <li><ExternalLink href={links.docs}>{messages.documentation}</ExternalLink></li>
        <li><ExternalLink href={links.repository}>{messages.aboutSourceCode}</ExternalLink></li>
        <li><ExternalLink href={links.issues}>{messages.reportIssue}</ExternalLink></li>
      </ul>
      <section className="about-section">
        <h3>{messages.aboutAuthorHeading}</h3>
        <p>{author.name}, {author.affiliation}</p>
        <p>
          <a href={`mailto:${author.email}`}>{author.email}</a>
          {" · "}
          <ExternalLink href={author.orcid}>{messages.aboutOrcid}</ExternalLink>
        </p>
      </section>
      <section className="about-section">
        <h3>{messages.aboutCiteHeading}</h3>
        <p>{messages.aboutCitePaper} {citation.paper} <ExternalLink href={citation.paper_doi_url}>{citation.paper_doi_url}</ExternalLink></p>
        <p>{messages.aboutCiteSoftware} <ExternalLink href={citation.software_doi_url}>{citation.software_doi_url}</ExternalLink></p>
      </section>
      <section className="about-section">
        <h3>{messages.aboutLicenseHeading}</h3>
        <p>{messages.aboutLicenseLine(ABOUT.license_name)} <ExternalLink href={links.license}>{messages.aboutLicenseText}</ExternalLink></p>
        <p className="about-muted">{messages.aboutBuiltWith(listedWithAnd(ABOUT.built_with))}</p>
      </section>
      {version !== null && (
        <section className="about-section">
          <h3>{messages.aboutRunningHeading}</h3>
          <p className="about-running">
            <span>{messages.versionLine(version)}</span>
            {device && <span>{device}</span>}
          </p>
          <p className="about-muted">{messages.aboutRunningHint}</p>
        </section>
      )}
    </DialogFrame>
  );
}
