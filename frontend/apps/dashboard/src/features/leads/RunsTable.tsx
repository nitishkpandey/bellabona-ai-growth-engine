import { savedAt, t } from "../../language";
import type { Text } from "../../language";
import { runUrl } from "../../routes/route";
import type { Run } from "./api";
import { hidden } from "./states";

const COLUMNS: Text[] = [
  "City and persona",
  "Saved",
  "Employers",
  "Research-ready",
  "Qualified",
  "New drafts",
];

export function RunsTable({ runs }: { runs: Run[] }) {
  return (
    <table role="table" className="runs">
      <caption className="hidden">{t("Saved runs, newest first")}</caption>
      <thead role="rowgroup">
        <tr role="row">
          {COLUMNS.map((name) => (
            <th role="columnheader" scope="col" key={name}>
              {t(name)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody role="rowgroup">
        {runs.map((run) => (
          <tr role="row" key={run.id}>
            <th role="rowheader" scope="row">
              {run.companies === null ? (
                `${run.city}, ${run.persona}`
              ) : (
                <a href={runUrl(run.id)}>
                  {run.city}, {run.persona}
                </a>
              )}
              {run.synthetic && <small>{t("Invented examples")}</small>}
            </th>
            <td role="cell" data-label={t("Saved")}>
              {savedAt(run.saved_at)}
            </td>
            <td role="cell" data-label={t("Employers")}>
              {run.companies === 0 ? t("None on file") : shown(run.companies)}
            </td>
            <td role="cell" data-label={t("Research-ready")}>
              {run.ranked === false && run.companies !== 0 ? t("Not ranked") : shown(run.ready)}
            </td>
            <td role="cell" data-label={t("Qualified")}>
              {shown(run.qualified)}
            </td>
            <td role="cell" data-label={t("New drafts")}>
              {shown(run.drafts)}
              {!!run.drafts && (
                <small>{t("{number} approved", { number: run.approved })}</small>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const shown = (value: number | null) => value ?? hidden();
