// A vanilla zustand store (`createStore`, a `cell` row as `create` has): one
// store per call, with no hook. Its function's `set` and the API's `setState`
// write it; `getState()` reads it, and an action read off the state runs the
// store's own function. Two stores never mix.
import "./zustand-kit";
import { createStore } from "zustand";

type Label = { label: string; relabel: (label: string) => void };
const labels = createStore<Label>()((set) => ({ label: "", relabel: (label) => set({ label }) }));
const other = createStore<{ label: string }>()(() => ({ label: "other" }));

export function LabelView() {
  return <b>{labels.getState().label}</b>; // @reaches zv-action,zv-set-state render-terminal
}
export function OtherView() {
  return <i>{other.getState().label}</i>; // @never-reaches zv-action,zv-set-state
}
export function relabel(next: string) {
  labels.getState().relabel(next); // @trace zv-action forward next @outcome zv-action ok
}
export function resetLabel(next: string) {
  labels.setState({ label: next }); // @trace zv-set-state forward next @outcome zv-set-state ok
}
