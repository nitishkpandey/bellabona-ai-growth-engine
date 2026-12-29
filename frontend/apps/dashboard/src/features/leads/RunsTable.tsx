import { savedAt } from "../../components/savedAt";
import { runUrl } from "../../routes/route";
import type { Run } from "./api";
import { HIDDEN } from "./states";

export function RunsTable({ runs }: { runs: Run[] }) {
  return (
    <table role="table" className="runs">
      <caption className="hidden">Saved runs, newest first</caption>
      <thead role="rowgroup">
        <tr role="row">
          {["City and persona", "Saved", "Employers", "Research-ready", "Qualified", "Drafts"].map(
            (name) => (
              <th role="columnheader" scope="col" key={name}>
                {name}
              </th>
            ),
          )}
        </tr>
      </thead>
      <tbody role="rowgroup">
        {runs.map((run) => (
          <tr role="row" key={run.id}>
            <th role="rowheader" scope="row">
              <a href={run.companies === null ? run.links.record : runUrl(run.id)}>
                {run.city}, {run.persona}
              </a>
              {run.synthetic && <small>Invented demo data</small>}
            </th>
            <td role="cell" data-label="Saved">
              {savedAt(run.saved_at)}
            </td>
            <td role="cell" data-label="Employers">
              {run.companies === 0 ? "None on file" : shown(run.companies)}
            </td>
            <td role="cell" data-label="Research-ready">
              {run.ranked === false && run.companies !== 0 ? "Not ranked" : shown(run.ready)}
            </td>
            <td role="cell" data-label="Qualified">
              {shown(run.qualified)}
            </td>
            <td role="cell" data-label="Drafts">
              {shown(run.drafts)}
              {!!run.drafts && <small>{run.approved} approved</small>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const shown = (value: number | null) => value ?? HIDDEN;
