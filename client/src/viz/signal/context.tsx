import { createContext, useContext, type Accessor, type JSX } from "solid-js";
import { buildCutoffs, SIGNAL_FILL, type Cutoffs, type Signal } from "./cutoffs";

/**
 * The current scope's cutoffs for the color metric. App builds them once from
 * the tree the sidebar and treemap both show, so every surface that reads
 * them colors a value the same way.
 */
const CutoffsContext = createContext<Accessor<Cutoffs>>(() => buildCutoffs(null, "complexity"));

export function CutoffsProvider(props: { cutoffs: Accessor<Cutoffs>; children: JSX.Element }) {
  return <CutoffsContext.Provider value={props.cutoffs}>{props.children}</CutoffsContext.Provider>;
}

export const useCutoffs = () => useContext(CutoffsContext);

/** The fill for a mention, or undefined for calm and N/A (which carry no color). */
export const signalFill = (signal: Signal): string | undefined =>
  signal === "red" ? SIGNAL_FILL.red : signal === "yellow" ? SIGNAL_FILL.yellow : undefined;
