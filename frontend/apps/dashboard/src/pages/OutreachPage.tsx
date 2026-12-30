import { Page } from "../components/layout/Page";
import type { Sequence, SequencesAnswer } from "../features/outreach/api";
import { DraftList } from "../features/outreach/DraftList";
import { t } from "../language";
import { outreachUrl, runDraftsUrl } from "../routes/route";

/** What a filter in the address asks for, in words. The server reads the same address. */
function asked(): string {
  const query = new URLSearchParams(window.location.search);
  const target = [query.get("city"), query.get("persona")].filter(Boolean).join(", ");
  return [
    target && t("for {target}", { target }),
    query.has("employer") && t("for one employer"),
  ]
    .filter(Boolean)
    .join(", ");
}

export function OutreachPage() {
  return (
    <Page<SequencesAnswer>
      section="outreach"
      url={`/api/v1/outreach/${window.location.search || "?run=newest"}`}
      list="sequences"
      title={() => t("Outreach drafts")}
    >
      {({ sequences, total, without_drafts, choices, instead_of }) => {
        const narrowed = asked();
        return (
          <>
            <h1>{t("Outreach drafts")}</h1>
            <p className="intro">
              {t(
                "Three emails and three LinkedIn messages per employer. You approve each one. Nothing is ever sent.",
              )}{" "}
              {sequences.some(({ drafts }) => drafts.some(({ english }) => english)) &&
                t("You read them in English here. The German text is the one you approve.")}
            </p>
            {narrowed && (
              <p className="path">
                <b>{t("Only drafts {selection}.", { selection: narrowed })}</b>{" "}
                <a href={outreachUrl}>{t("Open the newest run")}</a>
              </p>
            )}
            {instead_of && (
              <p className="note">
                {t("There are no drafts for {city} yet. These are the newest from another city.", {
                  city: instead_of,
                })}{" "}
                <a href="/dashboard/">{t("Open the overview")}</a>
              </p>
            )}
            {choices.length > 1 && (
              <div className="tabs" role="group" aria-label={t("Persona of the drafts")}>
                {choices.map(({ persona, run, open }) => (
                  <a key={run} href={runDraftsUrl(run)} aria-current={open ? "page" : undefined}>
                    {persona}
                  </a>
                ))}
              </div>
            )}
            {total === 0 && (
              <p className="empty">
                {t("No drafts here. Open the overview and choose “Rank and draft” for your city and persona.")}{" "}
                <a href="/dashboard/">{t("Open the overview")}</a>
              </p>
            )}
            {sequences.length > 0 && <InShort sequences={sequences} />}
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
              <OneSequence
                key={sequence.drafts[0]?.id}
                sequence={sequence}
                open={sequences.length === 1}
              />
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

const count = (drafts: Sequence["drafts"], wanted: string) =>
  drafts.filter(({ status }) => status === wanted).length;

/** What is true for the whole list is said once, above it. */
function InShort({ sequences }: { sequences: Sequence[] }) {
  const messages = sequences.flatMap(({ drafts }) => drafts);
  const targets = new Set(sequences.map(({ city, persona }) => `${city}, ${persona}`));
  const [target, another] = [...targets];
  const nobody = sequences.filter(({ to_role }) => to_role).length;
  return (
    <div className="in-short">
      {target && !another && <h2>{target}</h2>}
      <p className="facts">
        <span>
          <b>{new Set(sequences.map(({ employer }) => employer)).size}</b> {t("employers")}
        </span>
        <span>
          <b>{count(messages, "approved")}</b>{" "}
          {t("of {messages} messages approved", { messages: messages.length })}
        </span>
        {!another && nobody > 0 && (
          <span>
            <b>{nobody}</b>{" "}
            {t("without a known {persona}", { persona: sequences[0]?.persona ?? "" })}
          </span>
        )}
      </p>
      <small>
        {sequences.every(({ synthetic }) => synthetic) && `${t("Invented example.")} `}
        {sequences.every(({ preview }) => preview) && t("Internal preview: not a qualified lead.")}
      </small>
    </div>
  );
}

/** One line for each employer. Its messages are one click away. */
function OneSequence({ sequence, open }: { sequence: Sequence; open: boolean }) {
  const { employer, rank, city, persona, preview, to_role, synthetic, drafts } = sequence;
  const [approved, rejected] = [count(drafts, "approved"), count(drafts, "rejected")];
  return (
    <details className="sequence" open={open}>
      <summary>
        <h2>
          {rank !== null && `${rank}. `}
          {employer}
        </h2>
        <span>
          {t("{approved} approved, {rejected} rejected, {open} to review", {
            approved,
            rejected,
            open: drafts.length - approved - rejected,
          })}
        </span>
      </summary>
      <p>
        {city}, {persona}.{synthetic && ` ${t("Invented example.")}`}
        {preview && ` ${t("Internal preview: not a qualified lead.")}`}
        {to_role && ` ${t("No {persona} known there yet.", { persona })}`}
      </p>
      <DraftList drafts={drafts} />
    </details>
  );
}
