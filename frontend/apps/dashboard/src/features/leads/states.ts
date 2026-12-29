import { t } from "../../language";
import type { Text } from "../../language";

// The groups of the estimated research order: backend/engines/lead_engine/shortlist.py.
const STATES: Record<string, Text> = {
  ready: "Research-ready",
  incomplete: "Facts missing",
  review: "Needs a check",
  rejected: "Does not fit",
};

export const hidden = () => t("Not visible to you");

/** `ranked` is null for a person who may not see the research order. */
export function stateName(state: string | null, ranked: boolean | null = true) {
  if (state) return STATES[state] ? t(STATES[state]) : state;
  return ranked === null ? hidden() : t("Not ranked");
}
