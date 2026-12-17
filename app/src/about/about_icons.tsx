// The line icons of the About window and the ? menu, drawn like the theme button's sun and moon: 20 units square, a 1.6 stroke in the
// colour of the text. Every icon stands beside a word that names it, so each is hidden from screen readers.
const ICON_PROPS = { width: 16, height: 16, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor", strokeWidth: 1.6,
                     strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true, focusable: false } as const;

export function HelpIcon({ size = 18 }: { size?: number }) {
  return (
    <svg {...ICON_PROPS} width={size} height={size}>
      <circle cx="10" cy="10" r="7.25" />
      <path d="M7.9 7.9a2.1 2.1 0 1 1 2.95 1.92c-.52.24-.85.7-.85 1.25v.43M10 13.6v.01" />
    </svg>
  );
}

export const DocsIcon = () => (
  <svg {...ICON_PROPS}><path d="M4 4.5A1.5 1.5 0 0 1 5.5 3H16v11.5H5.5A1.5 1.5 0 0 0 4 16zM4 16a1.5 1.5 0 0 0 1.5 1.5H16M7.5 6.5h5M7.5 9h3.5" /></svg>
);

export const SourceIcon = () => <svg {...ICON_PROPS}><path d="M7 6 3 10l4 4M13 6l4 4-4 4M11.2 4.5l-2.4 11" /></svg>;

export const ArchiveIcon = () => (
  <svg {...ICON_PROPS}><rect x="3" y="4" width="14" height="4" rx="1" /><path d="M4.5 8v7.5a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1V8M8.5 11h3" /></svg>
);

export const IssueIcon = () => <svg {...ICON_PROPS}><circle cx="10" cy="10" r="7" /><path d="M10 6.5V11M10 13.6v.01" /></svg>;

export const MailIcon = () => (
  <svg {...ICON_PROPS}><rect x="3" y="5" width="14" height="10" rx="1.5" /><path d="m3.6 6 6.4 5 6.4-5" /></svg>
);

export const OrcidIcon = () => (
  <svg {...ICON_PROPS}>
    <circle cx="10" cy="10" r="7.5" />
    <path d="M7.4 8.2v4.6M7.4 6.4v.01M10 8.2v4.6h1.3a2.3 2.3 0 0 0 0-4.6z" />
  </svg>
);

export const CopyIcon = () => (
  <svg {...ICON_PROPS}><rect x="7" y="7" width="9.5" height="10" rx="1.5" /><path d="M13 4.6V4.5A1.5 1.5 0 0 0 11.5 3h-6A1.5 1.5 0 0 0 4 4.5v7A1.5 1.5 0 0 0 5.5 13h.2" /></svg>
);
