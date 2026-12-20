// The About window, opened from the ? menu of the top bar and from About in the start screen's footer. The app's symbol beside
// its name, the version and what the software does; a row of buttons to the documentation, the source code, the Zenodo archive
// and the issue page; the author with their email and ORCID; the published article to cite, with Copy citation; and a quiet foot
// with the licence, the main libraries and the device of this copy. The author, links and DOIs are in about.json, which
// tests/test_about_metadata.py holds to CITATION.cff and pyproject.toml. Every link opens in a new tab: the app stays open.
import { useEffect, useId, useState, type ReactNode } from "react";
import { DialogFrame } from "../common/dialogs";
import { listedWithAnd, messages } from "../messages";
import productSymbol from "../theme/favicon.svg";
import about from "./about.json";
import { ArchiveIcon, CopyIcon, DocsIcon, IssueIcon, MailIcon, OrcidIcon, SourceIcon } from "./about_icons";
import "./about.css";

export const ABOUT = about;

/** What Copy citation puts on the clipboard: the article's reference and its DOI. */
export const CITATION_TEXT = `${about.citation.paper} ${about.citation.paper_doi_url}`;

const COPIED_MILLISECONDS = 2000;

function ExternalLink({ href, className, children }: { href: string; className?: string; children: ReactNode }) {
  return <a href={href} className={className} target="_blank" rel="noopener noreferrer">{children}</a>;
}

function CopyCitationButton() {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), COPIED_MILLISECONDS);
    return () => window.clearTimeout(timer);
  }, [copied]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(CITATION_TEXT);
      setCopied(true);
    } catch {
      // A browser that refuses the clipboard leaves the text to select by hand.
    }
  };
  return (
    <button type="button" className="about-action" onClick={() => void copy()}>
      <CopyIcon />{copied ? messages.citationCopied : messages.copyCitation}
    </button>
  );
}

export function AboutDialog({ version, device, onClose }: {
  /** The service's version; null before the service has answered. */
  version: string | null;
  /** The GPU's name, or why the CPU is used; null while the GPU warms up or before the service has answered. */
  device: string | null;
  onClose: () => void;
}) {
  const { author, links, citation } = ABOUT;
  const authorId = useId(), citeId = useId();
  return (
    <DialogFrame title={messages.productName} busy={false} onClose={onClose} closeLabel={messages.closeAbout} className="about-dialog"
                 titleSymbol={<img className="about-symbol" src={productSymbol} alt="" />}>
      {version !== null && <p className="about-version">{messages.versionLine(version)}</p>}
      <p className="about-purpose">{messages.aboutPurpose}</p>

      <nav className="about-links" aria-label={messages.aboutLinks}>
        <ExternalLink href={links.docs} className="about-action"><DocsIcon />{messages.documentation}</ExternalLink>
        <ExternalLink href={links.repository} className="about-action"><SourceIcon />{messages.aboutGitHub}</ExternalLink>
        <ExternalLink href={citation.software_doi_url} className="about-action"><ArchiveIcon />{messages.aboutZenodo}</ExternalLink>
        <ExternalLink href={links.issues} className="about-action"><IssueIcon />{messages.reportIssue}</ExternalLink>
      </nav>

      <section className="about-section" aria-labelledby={authorId}>
        <h3 id={authorId}>{messages.aboutAuthorHeading}</h3>
        <p className="about-author-name">{author.name}</p>
        <p className="about-author-place">{author.affiliation}</p>
        <p className="about-contact">
          <a href={`mailto:${author.email}`}><MailIcon />{author.email}</a>
          <ExternalLink href={author.orcid}><OrcidIcon />{messages.aboutOrcid}</ExternalLink>
        </p>
      </section>

      <section className="about-section" aria-labelledby={citeId}>
        <h3 id={citeId}>{messages.aboutCiteHeading}</h3>
        <blockquote className="about-citation">
          {citation.paper} <ExternalLink href={citation.paper_doi_url}>{citation.paper_doi_url.replace("https://", "")}</ExternalLink>
        </blockquote>
        <div><CopyCitationButton /></div>
      </section>

      <footer className="about-foot">
        <p>
          {messages.aboutLicenseLead} <ExternalLink href={links.license}>{ABOUT.license_name}</ExternalLink>.{" "}
          {messages.aboutBuiltWith(listedWithAnd(ABOUT.built_with))}
        </p>
        <p>{messages.aboutMapData}</p>
        {device && <p>{messages.aboutDevice(device)}</p>}
      </footer>
    </DialogFrame>
  );
}
