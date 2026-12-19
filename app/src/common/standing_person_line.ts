// The project's numbers behind View from, the person height and the slope limit, as the last line of its tooltip in a view study and in a
// Views criterion, which have no fields for them.
import { formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import type { StandingPerson } from "../viewer/viewpoint";

export const standingPersonLine = (person: StandingPerson): string =>
  messages.standingPersonLine(withUnit(formattedNumber(person.height), "m"), formattedNumber(person.maxSlope));
