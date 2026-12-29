import { Page } from "../components/layout/Page";
import { savedAt } from "../components/savedAt";
import type { InboundAnswer } from "../features/inbound/api";
import { FollowUp } from "../features/inbound/FollowUp";

const day = (date: string) =>
  new Date(`${date}T12:00:00`).toLocaleDateString("en-GB", { dateStyle: "long" });

export function InboundPage() {
  return (
    <Page<InboundAnswer>
      section="Inbound"
      url="/api/v1/inbound/"
      list="requests"
      title={() => "Calculator requests"}
    >
      {({ requests, total, user, ...answer }, reload) => (
        <>
          <h1>Calculator requests</h1>
          <p className="intro">
            Visitors compare lunch costs on a separate public page and can leave a request. Each
            request gets one follow-up task here. Nobody is written to.
          </p>
          <p className="actions">
            {answer.calculator_url ? (
              <a className="main" href={answer.calculator_url}>
                Open the calculator page
              </a>
            ) : (
              <span>The calculator page is not running. Start the app with ./dev demo.</span>
            )}
          </p>
          {requests.length === 0 ? (
            <p className="empty">No requests yet. Test one with invented contact details.</p>
          ) : (
            <table role="table">
              <caption>Test requests</caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" scope="col">Company</th>
                  <th role="columnheader" scope="col">Contact</th>
                  <th role="columnheader" scope="col">Staff, as entered</th>
                  <th role="columnheader" scope="col">Came from ad</th>
                  <th role="columnheader" scope="col">Follow-up</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {requests.map((lead) => (
                  <tr role="row" key={lead.id}>
                    <th role="rowheader" scope="row">
                      <a href={lead.record}>{lead.company}</a>
                      <small>{savedAt(lead.created_at)}</small>
                      <small>Shown until {day(lead.delete_on)}, then deleted</small>
                    </th>
                    <td role="cell" className="contact">
                      {lead.name}
                      <small>{lead.email}</small>
                    </td>
                    <td role="cell" data-label="Staff, as entered">
                      {lead.headcount}
                    </td>
                    <td role="cell" data-label="Came from ad">
                      {lead.creative_id || "Unknown"}
                    </td>
                    <td role="cell" data-label="Follow-up">
                      {lead.task ? (
                        <FollowUp
                          task={lead.task}
                          company={lead.company}
                          user={user}
                          mayChange={answer.may_follow_up}
                          reload={reload}
                        />
                      ) : answer.may_see_tasks ? (
                        "No follow-up on file"
                      ) : (
                        "Not visible to your account"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {total > requests.length && (
            <p>
              These are the newest {requests.length} of {total} requests.{" "}
              <a href={answer.all_records}>All requests in the CRM tables</a>
            </p>
          )}
        </>
      )}
    </Page>
  );
}
