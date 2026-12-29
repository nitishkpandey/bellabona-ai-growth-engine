import { stateName } from "../../features/leads/states";
import type { Employer } from "../../features/overview/api";
import { t } from "../../language";
import { Checks } from "../Checks";

/** The roles keep it a table for screen readers when a phone shows each row as a block. */
export function EmployerTable({ employers }: { employers: Employer[] }) {
  return (
    <table role="table">
      <caption>{t("Employers in estimated research order, not verified")}</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">{t("Employer")}</th>
          <th role="columnheader" scope="col">{t("State")}</th>
          <th role="columnheader" scope="col">{t("Fit")}</th>
          <th role="columnheader" scope="col">{t("Missing facts")}</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {employers.map(({ id, name, state, checks, evidence, missing, url }) => (
          <tr role="row" key={id} data-state={state}>
            <th role="rowheader" scope="row">
              <a href={url}>{name}</a>
            </th>
            <td role="cell">
              <span className="state">{stateName(state)}</span>
            </td>
            <td role="cell" data-label={t("Fit")}>
              <Checks checks={checks} />
              {evidence && <small>{evidence}</small>}
            </td>
            <td role="cell" data-label={t("Missing facts")}>
              {missing || t("None")}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
