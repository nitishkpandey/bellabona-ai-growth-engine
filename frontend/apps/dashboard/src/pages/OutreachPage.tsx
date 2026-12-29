import { Page } from "../components/layout/Page";
import type { Sequence, SequencesAnswer } from "../features/outreach/api";
import { DraftList } from "../features/outreach/DraftList";
import { t } from "../language";
import { outreachUrl } from "../routes/route";

/** What the address asks for, in words. The server reads the same address. */
function asked(): string {
  const query = new URLSearchParams(window.location.search);
  const target = [query.get("city"), query.get("persona")].filter(Boolean).join(", ");
  return [
    target && t("for {target}", { target }),
    query.has("employer") && t("for one employer"),
    query.has("run") && t("of one saved run, in its order"),
  ]
    .filter(Boolean)
    .join(", ");
}

export function OutreachPage() {
  return (
    <Page<SequencesAnswer>
      section="outreach"
      url={`/api/v1/outreach/${window.location.search}`}
      list="sequences"
      title={() => t("Outreach drafts")}
    >
      {({ sequences, total, without_drafts }) => {
        const narrowed = asked();
        return (
          <>
            <h1>{t("Outreach drafts")}</h1>
            <p className="intro">
              {t(
                "Three emails and three LinkedIn messages per employer. You approve each one. Nothing is ever sent.",
              )}
            </p>
            {narrowed && (
              <p className="path">
                <b>{t("Only drafts {selection}.", { selection: narrowed })}</b>{" "}
                <a href={outreachUrl}>{t("Show all drafts")}</a>
              </p>
            )}
            {total === 0 && (
              <p className="empty">
                {t("No drafts here. Open the overview and choose “Rank and draft” for your city and persona.")}{" "}
                <a href="/dashboard/">{t("Open the overview")}</a>
              </p>
            )}
            {without_drafts.length > 0 && (
              <div className="note">
                <p>
                  <b>{t("Among the first ten, but without drafts:")}</b>
                </p>
                <ul>
                  {without_drafts.map(({ rank, employer, reason }) => (
                    <li key={rank}>
                      {rank}. {employer}: {reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {sequences.map((sequence) => (
              <OneSequence key={sequence.drafts[0]?.id} sequence={sequence} />
            ))}
            {total > sequences.length && (
              <p>
                {t("These are {shown} of {total} sequences.", { shown: sequences.length, total })}{" "}
                {t("Open a saved run or an employer to see its own.")}
              </p>
            )}
          </>
        );
      }}
    </Page>
  );
}

/** The first message that still needs a decision. The other steps are one click away. */
function OneSequence({ sequence }: { sequence: Sequence }) {
  const { employer, rank, city, persona, preview, to_role, synthetic, drafts } = sequence;
  const next = drafts.find(({ status }) => status === "pending") ?? drafts[0];
  const others = drafts.filter((draft) => draft !== next);
  const approved = drafts.filter(({ status }) => status === "approved").length;
  const rejected = drafts.filter(({ status }) => status === "rejected").length;
  return (
    <section className="sequence">
      <h2>
        {rank !== null && `${rank}. `}
        {employer}
      </h2>
      <p>
        {city}, {persona}.{synthetic && ` ${t("Invented example.")}`}
        {preview && ` ${t("Internal preview: not a qualified lead.")}`}
        {to_role && ` ${t("No {persona} known there yet.", { persona })}`}
      </p>
      {next && <DraftList drafts={[next]} />}
      <p>
        {t("{approved} approved, {rejected} rejected, {open} to review", {
          approved,
          rejected,
          open: drafts.length - approved - rejected,
        })}
      </p>
      {others.length > 0 && (
        <details>
          <summary>{t("The other {number} steps", { number: others.length })}</summary>
          <DraftList drafts={others} />
        </details>
      )}
    </section>
  );
}
