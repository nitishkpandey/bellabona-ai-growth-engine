import { Page } from "../components/layout/Page";
import { savedAt } from "../components/savedAt";
import { Synthetic } from "../components/Synthetic";
import type { DraftAnswer, Source } from "../features/outreach/api";
import { draftName, statusName } from "../features/outreach/api";
import { DraftList } from "../features/outreach/DraftList";
import { Review } from "../features/outreach/Review";
import { plain } from "../features/leads/plain";
import { sequenceUrl } from "../routes/route";

export function DraftPage({ draft: id }: { draft: string }) {
  return (
    <Page<DraftAnswer>
      section="Outreach"
      url={`/api/v1/outreach/${id}/`}
      list="draft"
      title={({ draft }) => `${draftName(draft)}, ${draft.employer}`}
    >
      {({ draft, sequence, may_review, user }, reload) => (
        <>
          <p className="path">
            <a href={sequenceUrl(draft.site, draft.persona)}>All drafts for this employer</a>
            {draft.links.employer && <a href={draft.links.employer}>Research on this employer</a>}
          </p>
          <h1>
            {draftName(draft)} to {draft.employer}
          </h1>
          <p className="intro">
            {draft.city}, {draft.persona}. {draft.timing}.
          </p>
          {draft.synthetic && <Synthetic />}
          {draft.preview && (
            <p className="note">Internal preview only: this company is not a qualified lead.</p>
          )}
          <article className="letter" lang="de">
            {draft.subject && <h2>{draft.subject}</h2>}
            <p>{draft.body}</p>
          </article>
          <p>
            <b data-review>{statusName(draft.status)}</b>
            {draft.reviewed_by &&
              draft.reviewed_at &&
              ` by ${draft.reviewed_by}, ${savedAt(draft.reviewed_at)}`}
          </p>
          {may_review ? (
            <Review draft={draft} user={user} reload={reload} />
          ) : (
            <p>Your account may read drafts but not review them.</p>
          )}
          <p>
            <a href={draft.links.record}>Edit the text in the CRM tables</a>. A changed text needs a
            new review.
          </p>
          <h2>The whole sequence</h2>
          <DraftList drafts={sequence} current={draft.id} />
          <Sources sources={draft.sources} />
          <p>
            Verified buyer for {draft.persona}: {draft.verified_buyer ? "yes" : "no"}.
          </p>
        </>
      )}
    </Page>
  );
}

function Sources({ sources }: { sources: Source[] }) {
  return (
    <table role="table">
      <caption>Where each statement comes from</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">Fact</th>
          <th role="columnheader" scope="col">Statement</th>
          <th role="columnheader" scope="col">Certainty</th>
          <th role="columnheader" scope="col">Source</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {sources.map(({ field, value, certainty, source, note }, place) => (
          <tr role="row" key={place}>
            <th role="rowheader" scope="row">
              {plain(field)}
            </th>
            <td role="cell">{plain(value)}</td>
            <td role="cell" data-label="Certainty">
              {certainty}
            </td>
            <td role="cell" data-label="Source">
              {source ? (
                <a href={source} target="_blank" rel="noopener noreferrer">
                  {source}
                </a>
              ) : (
                note || "No link on file"
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
