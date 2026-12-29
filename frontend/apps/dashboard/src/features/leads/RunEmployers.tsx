import { employerUrl } from "../../routes/route";
import type { EmployerRow, Run } from "./api";
import { stateName } from "./states";

export function RunEmployers({ run, employers }: { run: Run; employers: EmployerRow[] }) {
  return (
    <table role="table">
      <caption>Employers of this run</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">Employer</th>
          <th role="columnheader" scope="col">Research</th>
          <th role="columnheader" scope="col">Missing facts</th>
          <th role="columnheader" scope="col">Qualified lead</th>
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
            <td role="cell" data-label="Missing facts">
              {state === null ? stateName(state, run.ranked) : missing || "None"}
            </td>
            <td role="cell" data-label="Qualified lead">
              {qualified ? "Yes" : "No"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
