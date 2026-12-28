import type { Employer } from "../../features/overview/api";

const STATES: Record<string, string> = {
  ready: "Research-ready",
  incomplete: "Facts missing",
  rejected: "Does not fit",
};

/** The roles keep it a table for screen readers when a phone shows each row as a block. */
export function EmployerTable({ employers }: { employers: Employer[] }) {
  return (
    <table role="table">
      <caption>Employers in estimated research order, not verified</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">Employer</th>
          <th role="columnheader" scope="col">State</th>
          <th role="columnheader" scope="col">Fit</th>
          <th role="columnheader" scope="col">Missing facts</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {employers.map(({ id, name, state, fit, evidence, missing, url }) => (
          <tr role="row" key={id} data-state={state}>
            <th role="rowheader" scope="row">
              <a href={url}>{name}</a>
            </th>
            <td role="cell">
              <span className="state">{STATES[state] ?? state}</span>
            </td>
            <td role="cell" data-label="Fit">
              {fit || "Not recorded in this run"}
              {evidence && <small>{evidence}</small>}
            </td>
            <td role="cell" data-label="Missing facts">
              {missing || "None"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
