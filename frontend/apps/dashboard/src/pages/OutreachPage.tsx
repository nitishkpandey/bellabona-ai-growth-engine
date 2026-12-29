import { Page } from "../components/layout/Page";
import type { SequencesAnswer } from "../features/outreach/api";
import { DraftList } from "../features/outreach/DraftList";
import { outreachUrl } from "../routes/route";

/** What the address asks for, in words. The server reads the same address. */
function asked(): string {
  const query = new URLSearchParams(window.location.search);
  const target = [query.get("city"), query.get("persona")].filter(Boolean).join(", ");
  const place = query.has("run") ? "first written in one saved run" : "";
  const employer = query.has("employer") ? "for one employer" : "";
  return [target && `for ${target}`, employer, place].filter(Boolean).join(", ");
}

export function OutreachPage() {
  const narrowed = asked();
  return (
    <Page<SequencesAnswer>
      section="Outreach"
      url={`/api/v1/outreach/${window.location.search}`}
      list="sequences"
      title={() => "Outreach drafts"}
    >
      {({ sequences, total, all_records }) => (
        <>
          <h1>Outreach drafts</h1>
          <p className="intro">
            One sequence per employer: three emails and three LinkedIn messages. A person reads and
            approves each one. Nothing is ever sent.
          </p>
          {narrowed && (
            <p className="path">
              <b>Only drafts {narrowed}.</b> <a href={outreachUrl}>Show all drafts</a>
            </p>
          )}
          {total === 0 && (
            <p className="empty">
              No drafts here. On the <a href="/dashboard/">overview</a>, choose “Rank and draft” for
              your city and persona.
            </p>
          )}
          {sequences.map(({ employer, city, persona, preview, synthetic, drafts }) => (
            <section className="sequence" key={drafts[0]?.id}>
              <h2>{employer}</h2>
              <p>
                {city}, {persona}.{synthetic && " Invented demo employer."}
                {preview && " Internal preview: not a qualified lead."}
              </p>
              <DraftList drafts={drafts} />
            </section>
          ))}
          {total > sequences.length && (
            <p>
              These are {sequences.length} of {total} sequences.{" "}
              <a href={all_records}>All drafts in the CRM tables</a>
            </p>
          )}
        </>
      )}
    </Page>
  );
}
