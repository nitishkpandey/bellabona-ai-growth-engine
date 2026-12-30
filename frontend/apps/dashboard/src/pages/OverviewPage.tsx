import { useState } from "react";

import { Page } from "../components/layout/Page";
import type { Overview } from "../features/overview/api";
import { CampaignPanel } from "../features/overview/CampaignPanel";
import { Engines } from "../features/overview/Engines";
import { t } from "../language";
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
    const name = campaign ? `${campaign.city}, ${campaign.persona}` : t("Overview");
    return { found, campaign, name };
  }

  function choose(id: number) {
    setChosen(id);
    window.history.replaceState(null, "", overviewUrl(id)); // Going back returns to it.
  }

  return (
    <Page<Overview>
      section="overview"
      url="/api/v1/overview/"
      list="campaigns"
      title={(overview) => shown(overview).name}
    >
      {(overview) => {
        const { found, campaign, name } = shown(overview);
        return (
          <>
            {campaign && chosen !== null && !found && (
              <p className="note" role="status">
                {t("The campaign in this address does not exist. This is {name} instead.", { name })}
              </p>
            )}
            {overview.campaigns.length > 1 && campaign && (
              <label className="choice">
                {t("Campaign")}
                <select
                  value={campaign.id}
                  onChange={(event) => choose(Number(event.target.value))}
                >
                  {overview.campaigns.map(({ id, city, persona }) => (
                    <option key={id} value={id}>
                      {city}, {persona} ({t("no. {id}", { id })})
                    </option>
                  ))}
                </select>
              </label>
            )}
            {campaign ? (
              <CampaignPanel key={campaign.id} campaign={campaign} />
            ) : (
              <section className="empty">
                <h1>{t("Overview")}</h1>
                <p>
                  {overview.may_see_campaigns
                    ? t("There is no campaign yet. Start the app again: it creates one.")
                    : t(
                        "Your account may not open campaigns. Ask an administrator for the right to view them.",
                      )}
                </p>
              </section>
            )}
            <Engines engines={overview.engines} forecast={campaign?.forecast ?? null} />
          </>
        );
      }}
    </Page>
  );
}
