import { Page } from "../components/layout/Page";
import type { SettingsAnswer } from "../features/overview/settingsApi";
import { SettingsForm } from "../features/overview/SettingsForm";
import { t } from "../language";

export function CampaignPage({ campaign: id }: { campaign: string }) {
  return (
    <Page<SettingsAnswer>
      section="overview"
      url={`/api/v1/campaigns/${id}/`}
      list="campaign"
      title={() => t("Change city or persona")}
    >
      {(answer) => (
        <>
          <h1>{t("Change city or persona")}</h1>
          {/* A new version of the campaign starts the form afresh. */}
          <SettingsForm key={answer.campaign.seen} answer={answer} />
        </>
      )}
    </Page>
  );
}
