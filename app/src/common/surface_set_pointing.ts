// The surface set whose row is pointed at (design/surface-set-hover.md): the workspace gives the setter to every list of sets through
// this context (the Site box's Test surfaces box, a criterion's Test surfaces and view target lists), so the lists inside the cards need
// no prop for it. The setter takes the set's file name, or null when no row is pointed at. Without a provider the rows report nothing.
import { createContext } from "react";

export const SurfaceSetPointingContext = createContext<((file: string | null) => void) | null>(null);
