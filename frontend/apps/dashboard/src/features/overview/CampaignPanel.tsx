import type { ReactNode } from "react";

import { StaffForm } from "../../components/StaffForm";
import { EmployerTable } from "../../components/tables/EmployerTable";
import type { Campaign, SavedCampaign } from "./api";

const savedAt = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "long",
  timeStyle: "short",
  timeZone: "Europe/Berlin",
});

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
            <a href={links.campaign}>Change city or persona</a>
            <a href={links.launch_plan}>Launch plan</a>
            {links.runs && <a href={links.runs}>All saved runs</a>}
          </p>
        </div>
        {saved && <Counts campaign={saved} />}
      </div>
      {campaign.notes.map((note) => (
        <p className="note" key={note}>
          {note}
        </p>
      ))}
      {saved && saved.employers.length > 0 && <EmployerTable employers={saved.employers} />}
      {saved && saved.employers.length > 0 && saved.companies > saved.employers.length && (
        <p className="rest">
          These are at most the first ten that are research-ready and the next ten that are not.
          The saved run holds all {saved.companies} employers.
        </p>
      )}
      {saved && links.refresh && (
        <div className="again">
          <Rank campaign={campaign} action={links.refresh} main={false} />
          <p>Ranks the research on file and writes drafts. Reads no website and sends nothing.</p>
        </div>
      )}
      {forecast && (
        <p className="forecast">
          The launch plan for {city} expects {forecast.companies} of {forecast.target} qualified
          leads for {forecast.spend}. That is a forecast, not a result.
        </p>
      )}
    </section>
  );
}

function SavedRun({ campaign }: { campaign: SavedCampaign }) {
  return (
    <>
      <p className="lead">
        Saved run of <time dateTime={campaign.saved_at}>{savedAt.format(new Date(campaign.saved_at))}</time>
      </p>
      {campaign.synthetic && <p className="invented">Demo data: these employers are invented.</p>}
      {campaign.companies === 0 && (
        <p>This run is complete, but no employer in {campaign.city} is on file.</p>
      )}
      {campaign.links.run && (
        <a className="main" href={campaign.links.run}>
          Open this saved run
        </a>
      )}
    </>
  );
}

function NoSavedRun({ campaign }: { campaign: Campaign }) {
  return (
    <>
      <p className="lead">No saved run for this city and persona yet.</p>
      {campaign.links.refresh ? (
        <>
          <Rank campaign={campaign} action={campaign.links.refresh} main />
          <p>Uses the research on file. Reads no website and sends nothing.</p>
        </>
      ) : (
        <p>Your account may not start one. Ask an administrator.</p>
      )}
    </>
  );
}

function Rank({ campaign, action, main }: { campaign: Campaign; action: string; main: boolean }) {
  return (
    <StaffForm action={action}>
      <button className={main ? "main" : undefined}>
        Rank and draft for {campaign.city}, {campaign.persona}
      </button>
    </StaffForm>
  );
}

function Counts({ campaign }: { campaign: SavedCampaign }) {
  const { companies, ready, qualified, drafts, links, persona } = campaign;
  return (
    <dl className="counts">
      <Count name="companies" number={companies} label="employers researched">
        In this saved run.
      </Count>
      <Count name="ready" number={ready} label="research-ready">
        Enough facts on file to prepare outreach. Not a lead yet.
      </Count>
      <Count name="qualified" number={qualified} label="qualified leads">
        Confirmed fit, a verified buyer and real interest. Research alone never reaches this.
      </Count>
      {drafts !== null && (
        <Count
          name="drafts"
          number={drafts}
          label={
            links.drafts ? <a href={links.drafts}>drafts on file for {persona}</a> : "drafts on file"
          }
        >
          Messages from this campaign’s runs for this city. Nothing is sent.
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
