import { savedAt, t } from "../../language";
import type { Call } from "./api";
import { Recording } from "./Recording";

export function CallTable({ calls, caption }: { calls: Call[]; caption: string }) {
  return (
    <table role="table">
      <caption>{caption}</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">{t("Call")}</th>
          <th role="columnheader" scope="col">{t("Result")}</th>
          <th role="columnheader" scope="col">{t("Next step")}</th>
          <th role="columnheader" scope="col">{t("Summary")}</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {calls.map((call) => (
          <tr role="row" key={call.id}>
            <th role="rowheader" scope="row">
              {t("Call {number}", { number: call.id })}
              <small>{t("{company} (invented company)", { company: call.company })}</small>
              {call.practises && (
                <small>
                  {t("Practice for:")} <a href={call.practises.url}>{call.practises.name}</a>
                </small>
              )}
              <small>{call.language === "de" ? t("Spoken: German") : t("Spoken: English")}</small>
              <small>{savedAt(call.created_at)}</small>
            </th>
            <td role="cell" data-label={t("Result")}>
              {call.outcome}
              {call.booked_for && (
                <small>{t("Invented time: {time}", { time: savedAt(call.booked_for) })}</small>
              )}
            </td>
            <td role="cell" data-label={t("Next step")}>
              {call.next_action}
              {call.links.talk && (
                <small>
                  <a href={call.links.talk}>{t("Open the call page")}</a>
                </small>
              )}
            </td>
            <td role="cell">
              {call.summary ? (
                <details>
                  <summary>{t("Read the summary")}</summary>
                  <p className="lines">{call.summary}</p>
                </details>
              ) : (
                t("No summary yet")
              )}
              {call.recording && <Recording url={call.recording} call={call.id} />}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
