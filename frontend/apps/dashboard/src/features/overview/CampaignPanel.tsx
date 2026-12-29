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
  const { city, persona, links, forecast } = campaign;
  const saved = campaign.state === "completed" ? campaign : null;
  return (
    <section data-campaign={campaign.id}>
      <div className="hero">
        <div>
          <h1>
            {city}, {persona}
          </h1>
          {saved ? <SavedRun campaign={saved} /> : <NoSavedRun campaign={campaign} />}
          <p className="more">
            <a href={links.campaign}>{t("Change city or persona")}</a>
            <a href={links.launch_plan}>{t("Launch plan")}</a>
          </p>
        </div>
        {saved && <Counts campaign={saved} />}
      </div>
      {saved?.companies === 0 && <Nobody city={city} />}
      {campaign.notes.map((note) => (
        <p className="note" key={note}>
          {note}
        </p>
      ))}
      {saved && saved.employers.length > 0 && <EmployerTable employers={saved.employers} />}
      {saved && saved.employers.length > 0 && saved.companies > saved.employers.length && (
        <p className="rest">
          {t(
            "These are at most the first ten that are research-ready and the next ten that are not. The saved run holds all {number} employers.",
            { number: saved.companies },
          )}
        </p>
      )}
      {saved && links.refresh && (
        <div className="again">
          <Rank campaign={campaign} action={links.refresh} main={false} />
          <p>
            {t("Ranks the research on file and writes drafts. Reads no website and sends nothing.")}
          </p>
        </div>
      )}
      {forecast && (
        <p className="forecast">
          {t(
            "The launch plan for {city} expects {companies} of {target} qualified leads for {spend}. That is a forecast, not a result.",
            { city, ...forecast },
          )}
        </p>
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
      {campaign.links.run && (
        <a className="main" href={campaign.links.run}>
          {t("Open this saved run")}
        </a>
      )}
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
  const { companies, ready, qualified, drafts, links, persona } = campaign;
  return (
    <dl className="counts">
      <Count name="companies" number={companies} label={t("employers researched")}>
        {t("In this saved run.")}
      </Count>
      <Count name="ready" number={ready} label={t("research-ready")}>
        {t("Offices with enough facts on file to prepare outreach. Not a lead yet.")}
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
          {t("Messages from this campaign’s runs for this city. Nothing is sent.")}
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
