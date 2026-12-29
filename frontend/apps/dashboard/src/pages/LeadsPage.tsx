import { Page } from "../components/layout/Page";
import type { RunsAnswer } from "../features/leads/api";
import { RunsTable } from "../features/leads/RunsTable";

export function LeadsPage() {
  return (
    <Page<RunsAnswer>
      section="Leads"
      url="/api/v1/leads/"
      list="runs"
      title={() => "Saved runs"}
    >
      {({ runs, total }) => (
        <>
          <h1>Saved runs</h1>
          <p className="intro">
            Each run is one city and one persona, ranked and saved at one moment. Open a run to see
            its employers. Older runs never change.
          </p>
          <dl className="terms">
            <div>
              <dt>Research-ready</dt>
              <dd>Offices with enough facts on file to prepare outreach. Not a lead yet.</dd>
            </div>
            <div>
              <dt>Qualified</dt>
              <dd>
                Confirmed fit, a verified buyer and real interest. Research alone never reaches
                this.
              </dd>
            </div>
            <div>
              <dt>Drafts</dt>
              <dd>First written by this run. A repeated run keeps the earlier drafts, which count there.</dd>
            </div>
          </dl>
          {runs.length > 0 ? (
            <RunsTable runs={runs} />
          ) : (
            <p className="empty">
              No run is saved yet. On the <a href="/dashboard/">overview</a>, choose “Rank and
              draft” for your city and persona.
            </p>
          )}
          {total > runs.length && (
            <p>
              These are the newest {runs.length} of {total} runs. The CRM table has all of them.
            </p>
          )}
          <p>
            <a href="/admin/crm/campaignrun/">Export a run as CSV</a>
          </p>
        </>
      )}
    </Page>
  );
}
