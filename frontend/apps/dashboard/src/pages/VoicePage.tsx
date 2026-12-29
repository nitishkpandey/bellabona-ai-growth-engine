import { Page } from "../components/layout/Page";
import { savedAt } from "../components/savedAt";
import type { Call, CallsAnswer } from "../features/voice/api";
import { StartCall } from "../features/voice/StartCall";

const LANGUAGES = { de: "Deutsch", en: "English" };

export function VoicePage() {
  return (
    <Page<CallsAnswer>
      section="Voice"
      url="/api/v1/voice/"
      list="calls"
      title={() => "Voice calls"}
    >
      {({ calls, start, total, all_records }) => (
        <>
          <h1>Voice calls</h1>
          <p className="intro">
            You speak as the prospect, and the agent runs on this computer. Every company, person
            and booking in these calls is invented.
          </p>
          {start.map((campaign) => (
            <StartCall key={campaign.id} start={campaign} />
          ))}
          {start.length === 0 && (
            <p className="note">No call can be started: there is no campaign, or your account may not.</p>
          )}
          {calls.length > 0 ? <Calls calls={calls} /> : <p className="empty">No call yet.</p>}
          {total > calls.length && (
            <p>
              These are the newest {calls.length} of {total} calls.{" "}
              <a href={all_records}>All calls in the CRM tables</a>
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
      <caption>Results in the CRM</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">Call</th>
          <th role="columnheader" scope="col">Result</th>
          <th role="columnheader" scope="col">Summary</th>
          <th role="columnheader" scope="col">Next step</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {calls.map((call) => (
          <tr role="row" key={call.id}>
            <th role="rowheader" scope="row">
              <a href={call.links.record}>
                {call.company}, call {call.id}
              </a>
              <small>
                {LANGUAGES[call.language]}, {savedAt(call.created_at)}
              </small>
            </th>
            <td role="cell">
              {call.outcome}
              {call.booked_for && <small>Invented time: {savedAt(call.booked_for)}</small>}
            </td>
            <td role="cell" className="lines">
              {call.summary || "No summary yet"}
            </td>
            <td role="cell" data-label="Next step">
              {call.next_action}
              {call.links.talk && (
                <small>
                  <a href={call.links.talk}>Open the call page</a>
                </small>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
