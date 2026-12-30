import { number, t } from "../language";
import type { TopEmployer } from "../features/leads/api";
import { Source } from "./Source";

/** What earned an employer its points, and what cost most. All of it was saved with the run. */
export function Reasons({ facts, gap, also }: Pick<TopEmployer, "facts" | "gap" | "also">) {
  return (
    <ul className="reasons">
      {facts.map((fact) => (
        <li key={fact.text}>
          {fact.text}
          <small>
            {fact.factor}:{" "}
            {number(fact.points)}/{number(fact.max)}
            {fact.source && (
              <>
                {", "}
                <Source address={fact.source} />
              </>
            )}
          </small>
        </li>
      ))}
      {gap && (
        <li data-gap>
          <b>{t("Biggest gap:")}</b> {[gap, ...also].join("; ")}
        </li>
      )}
    </ul>
  );
}
