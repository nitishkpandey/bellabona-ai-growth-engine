import { Page } from "../components/layout/Page";
import type { Call, CallsAnswer } from "../features/voice/api";
import { StartCall } from "../features/voice/StartCall";
import { savedAt, t } from "../language";

export function VoicePage() {
  return (
    <Page<CallsAnswer>
      section="voice"
      url="/api/v1/voice/"
      list="calls"
      title={() => t("Voice calls")}
    >
      {({ calls, start, total, all_records }) => (
        <>
          <h1>{t("Voice calls")}</h1>
          <p className="intro">
            {t(
              "You speak as the prospect, and the agent runs on this computer. Every company, person and booking in these calls is invented.",
            )}
          </p>
          {start.map((campaign) => (
            <StartCall key={campaign.id} start={campaign} />
          ))}
          {start.length === 0 && (
            <p className="note">
              {t("No call can be started: there is no campaign, or your account may not.")}
            </p>
          )}
          {calls.length > 0 ? (
            <Calls calls={calls} />
          ) : (
            <p className="empty">{t("No call yet.")}</p>
          )}
          {total > calls.length && (
            <p>
              {t("These are the newest {shown} of {total} calls.", { shown: calls.length, total })}{" "}
              <a href={all_records}>{t("All calls in the CRM tables")}</a>
            </p>
          )}
        </>
      )}
    </Page>
  );
}

function Calls({ calls }: { calls: Call[] }) {
  return (
    <table role="table">
      <caption>{t("Results in the CRM")}</caption>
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
              {t("{company}, call {number}", { company: call.company, number: call.id })}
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
              <small>
                <a href={call.links.record}>{t("CRM record of call {number}", { number: call.id })}</a>
              </small>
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
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
