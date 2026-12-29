// The groups of the estimated research order: backend/engines/lead_engine/shortlist.py.
const STATES: Record<string, string> = {
  ready: "Research-ready",
  incomplete: "Facts missing",
  review: "Needs a check",
  rejected: "Does not fit",
};

export const HIDDEN = "Not visible to you";

/** `ranked` is null for a person who may not see the research order. */
export function stateName(state: string | null, ranked: boolean | null = true) {
  if (state) return STATES[state] ?? state;
  return ranked === null ? HIDDEN : "Not ranked";
}
