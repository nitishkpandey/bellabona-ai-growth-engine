import { Page } from "../components/layout/Page";
import type { RunsAnswer } from "../features/leads/api";
import { RunsTable } from "../features/leads/RunsTable";
import { t } from "../language";

export function LeadsPage() {
  return (
    <Page<RunsAnswer>
      section="leads"
      url="/api/v1/leads/"
      list="runs"
      title={() => t("Saved runs")}
    >
      {({ runs, total }) => (
        <>
          <h1>{t("Saved runs")}</h1>
          <p className="intro">
            {t(
              "One run is one city and one persona. Open it to see its employers. Research-ready is not a lead yet.",
            )}
          </p>
          {runs.length > 0 ? (
            <RunsTable runs={runs} />
          ) : (
            <p className="empty">
              {t("No run is saved yet. Open the overview and choose “Rank and draft” for your city and persona.")}{" "}
              <a href="/dashboard/">{t("Open the overview")}</a>
            </p>
          )}
          <details>
            <summary>{t("What the columns mean")}</summary>
          <dl className="terms">
            <div>
              <dt>{t("Research-ready")}</dt>
              <dd>
                {t("Offices with enough facts on file to prepare outreach. Not a lead yet.")}
              </dd>
            </div>
            <div>
              <dt>{t("Qualified")}</dt>
              <dd>
                {t(
                  "Confirmed fit, a verified buyer and real interest. Research alone never reaches this.",
                )}
              </dd>
            </div>
            <div>
              <dt>{t("Drafts")}</dt>
              <dd>
                {t(
                  "First written by this run. A repeated run keeps the earlier drafts, which count there.",
                )}
              </dd>
            </div>
          </dl>
          </details>
          {total > runs.length && (
            <p>
              {t("These are the newest {shown} of {total} runs. The CRM table has all of them.", {
                shown: runs.length,
                total,
              })}
            </p>
          )}
        </>
      )}
    </Page>
  );
}
