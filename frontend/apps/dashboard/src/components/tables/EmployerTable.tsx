import { stateName } from "../../features/leads/states";
import type { Employer } from "../../features/overview/api";
import { number, t } from "../../language";
import { Reasons } from "../Reasons";

/** The roles keep it a table for screen readers when a phone shows each row as a block. */
export function EmployerTable({ employers }: { employers: Employer[] }) {
  return (
    <table role="table" className="employers">
      <caption>{t("Employers in estimated research order, not verified")}</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">{t("Rank")}</th>
          <th role="columnheader" scope="col">{t("Employer")}</th>
          <th role="columnheader" scope="col">{t("Why here")}</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {employers.map(({ id, rank, name, state, points, tied, facts, gap, also, missing, url }) => (
          <tr role="row" key={id} data-state={state} data-rank={rank}>
            <td role="cell" className="rank">
              {rank}
            </td>
            <th role="rowheader" scope="row">
              {url ? <a href={url}>{name}</a> : name}
              <small>
                <span className="state">{stateName(state)}</span>
                {", "}
                {t("{points} of 100 points", { points: number(points) })}
              </small>
              {tied > 1 && <small>{t("Tied with {number} others", { number: tied - 1 })}</small>}
            </th>
            <td role="cell" data-label={t("Why here")}>
              {facts.length > 0 || gap ? (
                <>
                  <Reasons facts={facts} gap={gap} also={also} />
                  {state !== "ready" && missing && (
                    <small>
                      <b>{t("Missing facts")}:</b> {missing}
                    </small>
                  )}
                </>
              ) : (
                <>
                  <b>{t("Missing facts")}:</b> {missing || t("None")}
                </>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
