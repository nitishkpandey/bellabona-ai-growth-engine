import { Source } from "../../components/Source";
import { day, t } from "../../language";
import type { Evidence } from "./api";
import { plain } from "./plain";

export function EvidenceTable({ evidence }: { evidence: Evidence[] }) {
  return (
    <table role="table">
      <caption>{t("Evidence used in this run")}</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">{t("Fact")}</th>
          <th role="columnheader" scope="col">{t("Found")}</th>
          <th role="columnheader" scope="col">{t("Certainty")}</th>
          <th role="columnheader" scope="col">{t("Source")}</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {evidence.map((item, place) => (
          <tr role="row" key={place}>
            <th role="rowheader" scope="row">
              {item.field}
            </th>
            <td role="cell" data-label={t("Found")}>
              {plain(item.value)}
              {item.elsewhere && (
                <small>
                  {t("Applies to")}: {item.scope}
                </small>
              )}
            </td>
            <td role="cell" data-label={t("Certainty")}>
              {item.confidence}
            </td>
            <td role="cell" data-label={t("Source")}>
              {item.source ? <Source address={item.source} /> : t("No link on file")}
              <details>
                <summary>{t("Details")}</summary>
                <small>
                  {t("Applies to")}: {item.scope}
                </small>
                {item.event_date && <small>{t("Dated {date}", { date: day(item.event_date) })}</small>}
                {item.checked_on && (
                  <small>{t("Read on {date}", { date: day(item.checked_on) })}</small>
                )}
                {item.source && <small className="address">{item.source}</small>}
              </details>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
