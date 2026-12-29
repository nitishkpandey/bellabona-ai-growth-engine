import { Page } from "../components/layout/Page";
import { Nobody } from "../components/Nobody";
import { Synthetic } from "../components/Synthetic";
import type { RunAnswer } from "../features/leads/api";
import { RunEmployers } from "../features/leads/RunEmployers";
import { TopTen } from "../features/leads/TopTen";
import { savedAt, t } from "../language";
import { leadsUrl, overviewUrl } from "../routes/route";

export function RunPage({ run: id }: { run: string }) {
  return (
    <Page<RunAnswer>
      section="leads"
      url={`/api/v1/leads/${id}/`}
      list="employers"
      title={({ run }) => `${run.city}, ${run.persona}`}
    >
      {({ run, warning, settings, employers, top }) => {
        const several = employers.length !== run.companies; // Some have more than one office.
        return (
          <>
            <p className="path">
              <a href={leadsUrl}>{t("All saved runs")}</a>
              <a href={overviewUrl(run.campaign)}>{t("Overview of this campaign")}</a>
            </p>
            <h1>
              {run.city}, {run.persona}
            </h1>
            <p className="intro">
              {t("Saved run of {time}. It never changes.", { time: savedAt(run.saved_at) })}
            </p>
            {run.synthetic && <Synthetic />}
            {warning && <p className="note">{warning}</p>}
            {run.ranked === false && employers.length > 0 && (
              <p className="note">
                {t(
                  "This run was scored but never put in research order, so it names no research-ready employers.",
                )}
              </p>
            )}
            <p className="facts">
              <span>
                <b>{run.companies}</b> {t("employers")}
              </span>
              {several && (
                <span>
                  <b>{employers.length}</b> {t("offices")}
                </span>
              )}
              {run.ready !== null && run.ranked && (
                <span>
                  <b>{run.ready}</b> {several ? t("offices research-ready") : t("research-ready")}
                </span>
              )}
              <span>
                <b>{run.qualified}</b> {t("qualified leads")}
              </span>
              {run.links.drafts && (
                <a href={run.links.drafts}>
                  <b>{run.drafts}</b> {t("drafts for this run")}
                </a>
              )}
            </p>
            {top && top.length > 0 && <TopTen run={run} top={top} />}
            {employers.length > 0 ? (
              <RunEmployers run={run} employers={employers} />
            ) : (
              <Nobody city={run.city} />
            )}
            {employers.length > 0 && run.links.export && (
              <p className="more">
                <a href={run.links.export}>{t("Download as CSV")}</a>
              </p>
            )}
            <details>
              <summary>{t("Settings of this run")}</summary>
              <dl className="brief">
                {settings.map(({ name, value }) => (
                  <div key={name}>
                    <dt>{name}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
              </dl>
            </details>
          </>
        );
      }}
    </Page>
  );
}
