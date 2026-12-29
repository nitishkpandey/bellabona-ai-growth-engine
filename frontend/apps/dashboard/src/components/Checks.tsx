import { t } from "../language";
import type { Text } from "../language";

export interface Check {
  name: string;
  /** "yes", "no" or "unknown", never translated by the server. */
  answer: string;
}

const GROUPS: [string, Text][] = [
  ["yes", "Yes"],
  ["no", "No"],
  ["conflict", "Contradictory"],
  ["unknown", "Unknown"],
];

/** What fits, what does not and what nobody knows. Unknown is never the same as no. */
export function Checks({ checks }: { checks: Check[] }) {
  if (checks.length === 0) return <p>{t("Not recorded in this run")}</p>;
  return (
    <ul className="checks">
      {GROUPS.map(([answer, label]) => {
        const names = checks.filter((check) => check.answer === answer).map(({ name }) => name);
        return (
          names.length > 0 && (
            <li key={answer} data-answer={answer}>
              <b>{t(label)}:</b> {names.join(", ")}
            </li>
          )
        );
      })}
    </ul>
  );
}
