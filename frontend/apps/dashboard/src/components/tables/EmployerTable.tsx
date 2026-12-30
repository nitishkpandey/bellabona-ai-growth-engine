import { stateName } from "../../features/leads/states";
import type { Employer } from "../../features/overview/api";
import { number, t } from "../../language";
import { Source } from "../Source";

interface Props {
  employers: Employer[];
  title: string;
  /** Where all are in the same state, the title says it once. */
  states: boolean;
}

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The roles keep it a table for screen readers when a phone shows each row as a block. */
export function EmployerTable({ employers, title, states }: Props) {
  return (
    <table role="table" className="employers" aria-label={title}>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">{t("Rank")}</th>
          <th role="columnheader" scope="col">{t("Employer")}</th>
          <th role="columnheader" scope="col">{t("Points")}</th>
          <th role="columnheader" scope="col">{t("What we know")}</th>
          <th role="columnheader" scope="col">{t("Open points")}</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {employers.map(({ id, rank, name, state, points, tied, facts, open, missing, url }) => (
          <tr role="row" key={id} data-state={state} data-rank={rank}>
            <td role="cell" className="rank">
              {rank}
            </td>
            <th role="rowheader" scope="row">
              {url ? <a href={url}>{name}</a> : name}
              {states && <small>{stateName(state)}</small>}
            </th>
            <td role="cell" className="points" data-label={t("Points")}>
              <b>{number(points)}</b>/100
              {tied > 1 && <small>{t("shared by {number}", { number: tied })}</small>}
            </td>
            <td role="cell" data-label={t("What we know")}>
              {facts.length === 0 &&
                (open.length > 0
                  ? t("None on file")
                  : t("This run was saved before reasons were kept. Rank again to see them."))}
              <ul>
                {facts.map(({ text, source }) => (
                  <li key={text}>
                    <span>{text}</span> {source && <Source address={source} />}
                  </li>
                ))}
              </ul>
            </td>
            <td role="cell" data-label={t("Open points")}>
              {open.length > 0 ? sentence(open.join(", ")) : missing || t("None")}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
