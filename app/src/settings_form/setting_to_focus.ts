// The setting a link asks to focus (a warning's or a failure's Go to), given to the forms under the workspace. A group that holds it in a
// closed fold opens the fold in the render that asks, so the field is there when the workspace moves the focus to it.
import { createContext } from "react";

/** The setting to focus, a new object for each request; null when none is asked for. */
export const SettingToFocusContext = createContext<{ name: string } | null>(null);
