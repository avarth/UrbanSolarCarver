// The ? menu of the top bar, left of the theme button: the documentation and the issue page, each in a new tab, and the About
// dialog, which the caller opens. A small button like the theme button, so it stays out of the way.
import { ActionMenu } from "../common/ActionMenu";
import { messages } from "../messages";
import { ABOUT } from "./AboutDialog";

const ITEMS = [
  { key: "docs", label: messages.documentation },
  { key: "issues", label: messages.reportIssue },
  { key: "about", label: messages.aboutProduct },
];

export function HelpMenu({ onShowAbout }: { onShowAbout: () => void }) {
  const choose = (key: string) => {
    if (key === "about") return onShowAbout();
    window.open(key === "docs" ? ABOUT.links.docs : ABOUT.links.issues, "_blank", "noopener,noreferrer");
  };
  return (
    <ActionMenu label={messages.helpMenu} symbol={<span aria-hidden="true">{messages.helpMenuSymbol}</span>} items={ITEMS} onChoose={choose}
                className="help-menu" buttonClassName="top-bar-icon-button help-menu-button" />
  );
}
