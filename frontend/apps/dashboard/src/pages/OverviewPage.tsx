import { useEffect, useState } from "react";

import type { Problem } from "../features/overview/api";
import { CampaignPanel } from "../features/overview/CampaignPanel";
import { Engines } from "../features/overview/Engines";
import { messages } from "../features/overview/messages";
import type { OverviewState } from "../hooks/useOverview";

const CHOICE = "campaign";

function chosenInAddress(): number | null {
  const value = Number(new URLSearchParams(window.location.search).get(CHOICE));
  return Number.isInteger(value) && value > 0 ? value : null;
}

export function OverviewPage({ state, reload }: { state: OverviewState; reload: () => void }) {
  const { overview, checkedAt, problem } = state;
  const [chosen, setChosen] = useState(chosenInAddress);
  const found = overview?.campaigns.find(({ id }) => id === chosen);
  const campaign = found ?? overview?.campaigns[0];
  const name = campaign ? `${campaign.city}, ${campaign.persona}` : "Overview";

  useEffect(() => {
    document.title = `${name} | Growth engine CRM`;
  }, [name]);

  function choose(id: number) {
    setChosen(id);
    window.history.replaceState(null, "", `?${CHOICE}=${id}`); // Going back returns to it.
  }

  if (!overview) return problem ? <NoOverview problem={problem} reload={reload} /> : <Loading />;
  return (
    <>
      {messages.length > 0 && (
        <ul className="messages" aria-label="Result of your last action">
          {messages.map(({ level, text }, place) => (
            <li key={place} className={level}>
              {text}
            </li>
          ))}
        </ul>
      )}
      {problem && (
        <div className="problem" role="alert">
          <p>
            The numbers could not be checked. They are from {clock(checkedAt)} and may have changed.
          </p>
          <button type="button" onClick={reload}>
            Try again
          </button>
        </div>
      )}
      {campaign && chosen !== null && !found && (
        <p className="note" role="status">
          The campaign in this address does not exist. This is {name} instead.
        </p>
      )}
      {overview.campaigns.length > 1 && campaign && (
        <label className="choice">
          Campaign
          <select value={campaign.id} onChange={(event) => choose(Number(event.target.value))}>
            {overview.campaigns.map(({ id, city, persona }) => (
              <option key={id} value={id}>
                {city}, {persona} (no. {id})
              </option>
            ))}
          </select>
        </label>
      )}
      {campaign ? (
        <CampaignPanel key={campaign.id} campaign={campaign} />
      ) : (
        <section className="empty">
          <h1>Overview</h1>
          <p>
            {overview.may_see_campaigns
              ? "There is no campaign yet. Import one with the command manage.py import_campaign."
              : "Your account may not open campaigns. Ask an administrator for the right to view them."}
          </p>
        </section>
      )}
      <Engines engines={overview.engines} />
      {!problem && (
        <p className="checked" role="status" data-status>
          Numbers checked at {clock(checkedAt)}.
        </p>
      )}
    </>
  );
}

function clock(time: Date | null) {
  return time?.toLocaleTimeString("en-GB") ?? "an earlier visit";
}

function Loading() {
  return (
    <p className="empty" role="status">
      Loading the overview…
    </p>
  );
}

function NoOverview({ problem, reload }: { problem: Problem; reload: () => void }) {
  if (problem === "failed") {
    return (
      <section className="empty" role="alert">
        <h1>The overview could not be loaded</h1>
        <p>Check that the app is still running in your terminal, then try again.</p>
        <button type="button" className="main" onClick={reload}>
          Try again
        </button>
      </section>
    );
  }
  const signedOut = problem === "signed_out";
  const back = encodeURIComponent(window.location.pathname + window.location.search);
  return (
    <section className="empty" role="alert">
      <h1>{signedOut ? "You are signed out" : "Your account may not open this page"}</h1>
      <p>
        {signedOut
          ? "Sign in again to see the campaigns."
          : "Only staff accounts can see campaigns. Sign in with another account."}
      </p>
      <a className="main" href={`/admin/login/?next=${back}`}>
        Sign in
      </a>
    </section>
  );
}
