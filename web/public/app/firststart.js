// The pages before the website itself (safety notice, tour), driven by the first-start chart
// (ios/RowFrog/Charts/first-start.json, the app's FirstStartGate.swift reads it too; decision 0084).
// testdata/states/first-start.json holds the cases both run.
import { statechart } from "./statechart.js";

export const FIRST_START_GUARDS = ["safetyNeeded", "tourNeeded", "whatsNewReady"];
export const FIRST_START_ACTIONS = ["acceptSafety", "markTourSeen", "markWhatsNewSeen"];

/**
 * The gate, starting at "checking". `guard(name)` answers the chart's guards from what is stored;
 * `perform(name)` runs its actions. send(event) returns false when nothing takes the event; landing on
 * "checking" sends CHECK at once, so `page` is always a page: safety, tour, whatsNew or open.
 */
export function firstStartGate(chart, guard, perform) {
  const machine = statechart(chart);
  let state = machine.initial();
  const gate = {
    get page() { return state.at(-1); },
    send(event) {
      const step = machine.transition(state, event, guard);
      if (!step) return false;
      state = step.state;
      step.actions.forEach(perform);
      if (state.length === 1 && state[0] === "checking") gate.send("CHECK");
      return true;
    },
  };
  return gate;
}

/** The page to show now, from what is stored: the gate's answer to CHECK. */
export function firstStartPage(chart, guard) {
  const gate = firstStartGate(chart, guard, () => {});
  gate.send("CHECK");
  return gate.page;
}
