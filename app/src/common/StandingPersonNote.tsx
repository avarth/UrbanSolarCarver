// The project's numbers behind View from (the height of a person's eyes and the steepest surface a person can stand on), with a button to the
// window that changes them. Drawn under View from in a view study's settings and in a Views criterion, which have no fields for them.
import { formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import type { StandingPerson, Viewpoint } from "../viewer/viewpoint";

export function StandingPersonNote({ viewpoint, person, onChangeInProjectSettings }: { viewpoint: Viewpoint; person: StandingPerson; onChangeInProjectSettings: () => void }) {
  return (
    <p className="standing-person-note">
      {messages.standingPersonNote[viewpoint](withUnit(formattedNumber(person.height), "m"), formattedNumber(person.maxSlope))}{" "}
      <button type="button" className="link-button" onClick={onChangeInProjectSettings}>{messages.changeInProjectSettings}</button>
    </p>
  );
}
