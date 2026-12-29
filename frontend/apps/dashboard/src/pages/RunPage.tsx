import { Page } from "../components/layout/Page";
import { savedAt } from "../components/savedAt";
import { Synthetic } from "../components/Synthetic";
import type { RunAnswer } from "../features/leads/api";
import { RunEmployers } from "../features/leads/RunEmployers";
import { leadsUrl, overviewUrl } from "../routes/route";

export function RunPage({ run: id }: { run: string }) {
  return (
    <Page<RunAnswer>
      section="Leads"
      url={`/api/v1/leads/${id}/`}
      list="employers"
      title={({ run }) => `${run.city}, ${run.persona}`}
    >
      {({ run, warning, employers }) => {
        const several = employers.length !== run.companies; // Some have more than one office.
        return (
          <>
            <p className="path">
              <a href={leadsUrl}>All saved runs</a>
              <a href={overviewUrl(run.campaign)}>Overview of this campaign</a>
            </p>
            <h1>
              {run.city}, {run.persona}
            </h1>
            <p className="intro">Saved run of {savedAt(run.saved_at)}. It never changes.</p>
            {run.synthetic && <Synthetic />}
            {warning && <p className="note">{warning}</p>}
            {run.ranked === false && employers.length > 0 && (
              <p className="note">
                This run was scored but never put in research order, so it names no research-ready
                employers.
              </p>
            )}
            <p className="facts">
              <span>
                <b>{run.companies}</b> employers
              </span>
              {several && (
                <span>
                  <b>{employers.length}</b> offices
                </span>
              )}
              {run.ready !== null && run.ranked && (
                <span>
                  <b>{run.ready}</b> {several && "offices "}research-ready
                </span>
              )}
              <span>
                <b>{run.qualified}</b> qualified leads
              </span>
              {run.links.drafts && (
                <a href={run.links.drafts}>
                  <b>{run.drafts}</b> drafts first written in this run
                </a>
              )}
            </p>
            {employers.length > 0 ? (
              <RunEmployers run={run} employers={employers} />
            ) : (
              <p>This run is complete, but no employer in {run.city} is on file.</p>
            )}
            <p>
              <a href={run.links.record}>Settings of this run in the CRM tables</a>
            </p>
          </>
        );
      }}
    </Page>
  );
}
