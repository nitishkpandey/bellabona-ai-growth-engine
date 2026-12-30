import { Page } from "../components/layout/Page";
import type { CallsAnswer } from "../features/voice/api";
import { CallTable } from "../features/voice/CallTable";
import { StartCall } from "../features/voice/StartCall";
import { t } from "../language";

export function VoicePage() {
  return (
    <Page<CallsAnswer>
      section="voice"
      url="/api/v1/voice/"
      list="calls"
      title={() => t("Voice calls")}
    >
      {({ calls, start, total }) => (
        <>
          <h1>{t("Voice calls")}</h1>
          <p className="intro">
            {t(
              "You speak as the prospect, and the agent runs on this computer. Every company, person and booking in these calls is invented.",
            )}
          </p>
          {start.map((campaign) => (
            <StartCall key={campaign.id} start={campaign} />
          ))}
          {start.length === 0 && (
            <p className="note">
              {t("No call can be started: there is no campaign, or your account may not.")}
            </p>
          )}
          {calls.length > 0 ? (
            <CallTable calls={calls} caption={t("Results in the CRM")} />
          ) : (
            <p className="empty">{t("No call yet.")}</p>
          )}
          {total > calls.length && (
            <p>
              {t("These are the newest {shown} of {total} calls.", { shown: calls.length, total })}
            </p>
          )}
        </>
      )}
    </Page>
  );
}
