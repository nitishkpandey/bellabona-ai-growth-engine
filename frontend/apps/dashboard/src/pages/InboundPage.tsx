import { Page } from "../components/layout/Page";
import { Confirmed } from "../components/Confirmed";
import type { InboundAnswer, RequestsOfAd } from "../features/inbound/api";
import { FollowUp } from "../features/inbound/FollowUp";
import { current, day, number, savedAt, t } from "../language";
import { adUrl } from "../routes/route";

export function InboundPage() {
  return (
    <Page<InboundAnswer>
      section="inbound"
      url="/api/v1/inbound/"
      list="requests"
      title={() => t("Calculator requests")}
    >
      {({ requests, total, ads, may_see_ads, user, ...answer }, reload) => (
        <>
          <h1>{t("Calculator requests")}</h1>
          <p className="intro">
            {t(
              "Visitors compare lunch costs on a separate public page and can leave a request. Each request gets one follow-up task here. Nobody is written to.",
            )}
          </p>
          <p className="actions">
            {answer.calculator_url ? (
              <a className="main" href={`${answer.calculator_url}?lang=${current()}`}>
                {t("Open the calculator page")}
              </a>
            ) : (
              <span>{t("The calculator page is not running. Start the app with ./dev.")}</span>
            )}
          </p>
          {requests.length === 0 ? (
            <p className="empty">
              {t("No requests yet. Test one with invented contact details.")}
            </p>
          ) : (
            <table role="table">
              <caption>{t("Test requests")}</caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" scope="col">{t("Company")}</th>
                  <th role="columnheader" scope="col">{t("Staff, as entered")}</th>
                  <th role="columnheader" scope="col">{t("Submitted")}</th>
                  <th role="columnheader" scope="col">{t("Follow-up")}</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {requests.map((lead) => (
                  <tr role="row" key={lead.id}>
                    <th role="rowheader" scope="row">
                      {lead.company}
                      <details>
                        <summary>{t("Contact and origin")}</summary>
                        <p className="contact">
                          {lead.name}
                          <small>{lead.email}</small>
                          <small>
                            {t("Came from ad")}: {lead.creative_id || t("Unknown")}
                          </small>
                          <small>
                            {t("Shown until {date}, then deleted", { date: day(lead.delete_on) })}
                          </small>
                        </p>
                        {answer.may_delete && (
                          <Confirmed
                            action={t("Delete this request")}
                            warning={t("The request and its follow-up are deleted for good.")}
                            url={`/api/v1/inbound/${lead.id}/delete/`}
                            user={user}
                            reload={reload}
                          />
                        )}
                      </details>
                    </th>
                    <td role="cell" data-label={t("Staff, as entered")}>
                      {number(lead.headcount)}
                    </td>
                    <td role="cell" data-label={t("Submitted")}>
                      {savedAt(lead.created_at)}
                    </td>
                    <td role="cell" data-label={t("Follow-up")}>
                      {lead.task ? (
                        <FollowUp
                          task={lead.task}
                          company={lead.company}
                          user={user}
                          mayChange={answer.may_follow_up}
                          reload={reload}
                        />
                      ) : answer.may_see_tasks ? (
                        t("No follow-up on file")
                      ) : (
                        t("Not visible to your account")
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {total > requests.length && (
            <p>
              {t("These are the newest {shown} of {total} requests.", {
                shown: requests.length,
                total,
              })}
            </p>
          )}
          {ads.length > 0 && <PerAd ads={ads} visible={may_see_ads} />}
        </>
      )}
    </Page>
  );
}

function PerAd({ ads, visible }: { ads: RequestsOfAd[]; visible: boolean }) {
  return (
    <section className="group">
      <h2>{t("Requests per ad")}</h2>
      <p>
        {t(
          "Counted from the ad in the visitor’s link. Deleted requests no longer count. These are numbers only: a few requests do not show which ad is better.",
        )}
      </p>
      <ul className="per-ad">
        {ads.map(({ creative_id, requests, ad }) => (
          <li key={creative_id} data-ad={creative_id}>
            <b>{number(requests)}</b>
            <span>
              {ad ? (
                <a href={adUrl(ad.id)} lang={ad.language}>
                  {ad.hook}
                </a>
              ) : creative_id ? (
                visible ? t("An ad that is not listed here") : t("Not visible to your account")
              ) : (
                t("Without an ad in the link")
              )}
              {creative_id && <small>{creative_id}</small>}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
