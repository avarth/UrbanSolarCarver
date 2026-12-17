// The ? menu of the top bar, left of the theme button: the documentation and the issue page, each in a new tab, and the About
// dialog, which the caller opens. A line icon without a frame, drawn like the theme button's sun and moon; the frame shows on hover
// and while the menu is open, as on the Settings button, so the theme button stays the one framed button at the end of the bar.
import { ActionMenu } from "../common/ActionMenu";
import { messages } from "../messages";
import { ABOUT } from "./AboutDialog";
import { HelpIcon } from "./about_icons";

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
    <ActionMenu label={messages.helpMenu} symbol={<HelpIcon />} items={ITEMS} onChoose={choose}
                className="help-menu" buttonClassName="help-menu-button" />
  );
}
