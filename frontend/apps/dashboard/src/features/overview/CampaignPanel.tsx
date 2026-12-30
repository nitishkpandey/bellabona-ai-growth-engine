import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { Nobody } from "../../components/Nobody";
import { NoResearch } from "../../components/NoResearch";
import { StaffForm } from "../../components/StaffForm";
import { Synthetic } from "../../components/Synthetic";
import { EmployerTable } from "../../components/tables/EmployerTable";
import { savedAt, t } from "../../language";
import type { Campaign, SavedCampaign } from "./api";

export function CampaignPanel({ campaign }: { campaign: Campaign }) {
  const { city, persona, links } = campaign;
  const saved = campaign.state === "completed" ? campaign : null;
  return (
    <section data-campaign={campaign.id}>
      <div className="hero">
        <div>
          <h1>
            {city}, {persona}
          </h1>
          {saved ? <SavedRun campaign={saved} /> : <NoSavedRun campaign={campaign} />}
        </div>
        <div className="next">
          {saved?.links.run && (
            <a className="main" href={saved.links.run}>
              {t("Open this saved run")}
            </a>
          )}
          <a className="second" href={links.campaign}>
            {t("Change city or persona")}
          </a>
          <a className="second" href={links.launch_plan}>
            {t("Launch plan")}
          </a>
        </div>
        {saved && <Counts campaign={saved} />}
      </div>
      {saved?.companies === 0 && <Nobody city={city} />}
      {campaign.notes.map((note) => (
        <p className="note" key={note}>
          {note}
        </p>
      ))}
      {saved && saved.employers.length > 0 && <Employers campaign={saved} />}
      {saved && links.refresh && (
        <div className="again">
          <p>
            <b>{t("New research or changed settings?")}</b>{" "}
            {t("Then rank again. It makes a new run and sends nothing.")}
          </p>
          <Rank campaign={campaign} action={links.refresh} main={false} />
        </div>
      )}
    </section>
  );
}

function Employers({ campaign }: { campaign: SavedCampaign }) {
  const { employers, listed, links } = campaign;
  const ready = employers.filter(({ state }) => state === "ready");
  const others = employers.filter(({ state }) => state !== "ready");
  const next = t("The next {number}, with facts missing", { number: others.length });
  return (
    <section className="first" aria-labelledby="first">
      <div>
        <h2 id="first">{t("Whom to look at first")}</h2>
        <p>{t("Estimated from public sources. No person has checked it yet.")}</p>
        {links.export && (
          <a className="second" href={links.export}>
            {t("Download all {number} as CSV", { number: listed })}
          </a>
        )}
      </div>
      {ready.length > 0 && (
        <EmployerTable employers={ready} title={t("Research-ready")} states={false} />
      )}
      {others.length > 0 && (
        <details open={ready.length === 0}>
          <summary>{next}</summary>
          <EmployerTable employers={others} title={next} states={others.some(({ state }) => state !== "incomplete")} />
        </details>
      )}
    </section>
  );
}

function SavedRun({ campaign }: { campaign: SavedCampaign }) {
  return (
    <>
      <p className="lead">
        <time dateTime={campaign.saved_at}>
          {t("Saved run of {time}", { time: savedAt(campaign.saved_at) })}
        </time>
      </p>
      {campaign.synthetic && <Synthetic />}
    </>
  );
}

function NoSavedRun({ campaign }: { campaign: Campaign }) {
  if (!campaign.research) return <NoResearch />;
  return (
    <>
      <p className="lead">{t("No saved run for this city and persona yet.")}</p>
      {campaign.links.refresh ? (
        <>
          <Rank campaign={campaign} action={campaign.links.refresh} main />
          <p>{t("Uses the research on file. Reads no website and sends nothing.")}</p>
        </>
      ) : (
        <p>{t("Your account may not start one. Ask an administrator.")}</p>
      )}
    </>
  );
}

const newNumber = () => crypto.randomUUID();

function Rank({ campaign, action, main }: { campaign: Campaign; action: string; main: boolean }) {
  // The same number for a double click or a repeated request, so the server makes one run.
  const [request, setRequest] = useState(newNumber);
  useEffect(() => {
    // Somebody who goes back to this page and clicks again wants another run.
    const back = (event: PageTransitionEvent) => event.persisted && setRequest(newNumber());
    window.addEventListener("pageshow", back);
    return () => window.removeEventListener("pageshow", back);
  }, []);
  return (
    <StaffForm action={action}>
      <input type="hidden" name="request" value={request} />
      <button className={main ? "main" : undefined}>
        {t("Rank and draft for {city}, {persona}", {
          city: campaign.city,
          persona: campaign.persona,
        })}
      </button>
    </StaffForm>
  );
}

function Counts({ campaign }: { campaign: SavedCampaign }) {
  const { companies, ready, not_ready, qualified, drafts, drafted, links, persona } = campaign;
  return (
    <dl className="counts">
      <Count name="companies" number={companies} label={t("employers researched")}>
        {t("In this saved run.")}
      </Count>
      <Count name="ready" number={ready} label={t("research-ready")}>
        {not_ready > 0
          ? t("Enough facts on file to prepare outreach. Not a lead yet. Not ready: {number}.", {
              number: not_ready,
            })
          : t("Offices with enough facts on file to prepare outreach. Not a lead yet.")}
      </Count>
      <Count name="qualified" number={qualified} label={t("qualified leads")}>
        {t("Confirmed fit, a verified buyer and real interest. Research alone never reaches this.")}
      </Count>
      {drafts !== null && (
        <Count
          name="drafts"
          number={drafts}
          label={
            links.drafts ? (
              <a href={links.drafts}>{t("drafts on file for {persona}", { persona })}</a>
            ) : (
              t("drafts on file")
            )
          }
        >
          {t("Emails and LinkedIn messages. Employers: {number}. Nothing is sent.", { number: drafted ?? 0 })}
        </Count>
      )}
    </dl>
  );
}

function Count(props: { name: string; number: number; label: ReactNode; children: ReactNode }) {
  return (
    <div data-count={props.name}>
      <dt>
        <b>{props.number}</b> {props.label}
      </dt>
      <dd>{props.children}</dd>
    </div>
  );
}
