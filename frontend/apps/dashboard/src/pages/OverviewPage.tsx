import { useState } from "react";

import { Page } from "../components/layout/Page";
import type { Overview } from "../features/overview/api";
import { CampaignPanel } from "../features/overview/CampaignPanel";
import { Engines } from "../features/overview/Engines";
import { messages } from "../features/overview/messages";
import { overviewUrl } from "../routes/route";

function chosenInAddress(): number | null {
  const value = Number(new URLSearchParams(window.location.search).get("campaign"));
  return Number.isInteger(value) && value > 0 ? value : null;
}

export function OverviewPage() {
  const [chosen, setChosen] = useState(chosenInAddress);

  function shown({ campaigns }: Overview) {
    const found = campaigns.find(({ id }) => id === chosen);
    const campaign = found ?? campaigns[0];
    const name = campaign ? `${campaign.city}, ${campaign.persona}` : "Overview";
    return { found, campaign, name };
  }

  function choose(id: number) {
    setChosen(id);
    window.history.replaceState(null, "", overviewUrl(id)); // Going back returns to it.
  }

  return (
    <Page<Overview>
      section="Overview"
      url="/api/v1/overview/"
      list="campaigns"
      title={(overview) => shown(overview).name}
    >
      {(overview) => {
        const { found, campaign, name } = shown(overview);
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
            {campaign && chosen !== null && !found && (
              <p className="note" role="status">
                The campaign in this address does not exist. This is {name} instead.
              </p>
            )}
            {overview.campaigns.length > 1 && campaign && (
              <label className="choice">
                Campaign
                <select
                  value={campaign.id}
                  onChange={(event) => choose(Number(event.target.value))}
                >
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
          </>
        );
      }}
    </Page>
  );
}
