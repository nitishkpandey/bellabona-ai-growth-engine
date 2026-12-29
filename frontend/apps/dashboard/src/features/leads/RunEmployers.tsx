import { t } from "../../language";
import { employerUrl } from "../../routes/route";
import type { EmployerRow, Run } from "./api";
import { stateName } from "./states";

export function RunEmployers({ run, employers }: { run: Run; employers: EmployerRow[] }) {
  return (
    <table role="table">
      <caption>{t("Employers of this run")}</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">{t("Employer")}</th>
          <th role="columnheader" scope="col">{t("Research")}</th>
          <th role="columnheader" scope="col">{t("Missing facts")}</th>
          <th role="columnheader" scope="col">{t("Qualified lead")}</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {employers.map(({ id, name, address, state, missing, qualified }) => (
          <tr role="row" key={id} data-state={state}>
            <th role="rowheader" scope="row">
              <a href={employerUrl(run.id, id)}>{name}</a>
              <small>{address}</small>
            </th>
            <td role="cell">
              <span className="state">{stateName(state, run.ranked)}</span>
            </td>
            <td role="cell" data-label={t("Missing facts")}>
              {state === null ? stateName(state, run.ranked) : missing || t("None")}
            </td>
            <td role="cell" data-label={t("Qualified lead")}>
              {qualified ? t("Yes") : t("No")}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
