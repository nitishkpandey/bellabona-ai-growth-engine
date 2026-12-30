import { Reasons } from "../../components/Reasons";
import { number, t } from "../../language";
import { employerUrl } from "../../routes/route";
import type { Run, TopEmployer } from "./api";
import { stateName } from "./states";

/** The first ten of the saved order. Everything here was saved with the run. */
export function TopTen({ run, top }: { run: Run; top: TopEmployer[] }) {
  return (
    <section className="top" aria-labelledby="top">
      <h2 id="top">{t("The first {number} and why", { number: top.length })}</h2>
      <p>
        {t("An estimate from public sources. It only decides whom to research first.")}
        {top.some(({ tied }) => tied > 1) &&
          ` ${t("Where employers share a place, their order means nothing.")}`}
      </p>
      <ol>
        {top.map(({ id, rank, name, state, points, tied, facts, gap, also }) => (
          <li key={id} data-rank={rank} data-state={state}>
            <b className="rank">{rank}</b>
            <div>
              <h3>
                <a href={employerUrl(run.id, id)}>{name}</a>
              </h3>
              <p>
                <span className="state">{stateName(state, run.ranked)}</span>
                {", "}
                {number(points)}/100
                {tied > 1 && `, ${t("shared by {number}", { number: tied })}`}
              </p>
              {facts.length === 0 && gap === null && (
                <p>{t("This run was saved before reasons were kept. Rank again to see them.")}</p>
              )}
              <Reasons facts={facts} gap={gap} also={also} />
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
