import { useState } from "react";

import { Page } from "../components/layout/Page";
import { Source } from "../components/Source";
import { Synthetic } from "../components/Synthetic";
import type { Draft, DraftAnswer, Source as Fact } from "../features/outreach/api";
import { draftName, statusName, timingName } from "../features/outreach/api";
import { DraftList } from "../features/outreach/DraftList";
import { EditText } from "../features/outreach/EditText";
import { Review } from "../features/outreach/Review";
import { plain } from "../features/leads/plain";
import { savedAt, t } from "../language";
import { sequenceUrl } from "../routes/route";

export function DraftPage({ draft: id }: { draft: string }) {
  return (
    <Page<DraftAnswer>
      section="outreach"
      url={`/api/v1/outreach/${id}/`}
      list="draft"
      title={({ draft }) => `${draftName(draft)}, ${draft.employer}`}
    >
      {({ draft, sequence, may_review, may_edit, user }, reload) => (
        <>
          <p className="path">
            <a href={sequenceUrl(draft.site, draft.persona)}>{t("All drafts for this employer")}</a>
            {draft.links.employer && (
              <a href={draft.links.employer}>{t("Research on this employer")}</a>
            )}
          </p>
          <h1>
            {t("{draft} to {employer}", { draft: draftName(draft), employer: draft.employer })}
          </h1>
          <p className="intro">
            {draft.city}, {draft.persona}. {timingName(draft.timing)}. {t("Draft language: German")}.
          </p>
          {draft.synthetic && <Synthetic />}
          <div className="letters">
            {draft.translation && (
              <article className="translation" lang="en">
                <small>{t("In English, only for reading")}</small>
                {draft.translation.subject && <h2>{draft.translation.subject}</h2>}
                <p>{draft.translation.body}</p>
              </article>
            )}
            <article>
              {draft.translation && <small>{t("In German, the text you approve")}</small>}
              <div className="letter" lang="de">
                {draft.subject && <h2>{draft.subject}</h2>}
                <p>{draft.body}</p>
              </div>
            </article>
          </div>
          <BeforeDeciding draft={draft} />
          <p>
            <b data-review>{statusName(draft.status)}</b>
            {draft.reviewed_by &&
              draft.reviewed_at &&
              ` ${t("by {name}, {time}", {
                name: draft.reviewed_by,
                time: savedAt(draft.reviewed_at),
              })}`}
          </p>
          <Decision {...{ draft, may_review, may_edit, user, reload }} />
          <details>
            <summary>{t("The whole sequence")}</summary>
            <DraftList drafts={sequence} current={draft.id} />
          </details>
          <details>
            <summary>{t("Where each statement comes from")}</summary>
            <Sources sources={draft.sources} />
          </details>
        </>
      )}
    </Page>
  );
}

interface DecisionProps extends Pick<DraftAnswer, "draft" | "may_review" | "may_edit" | "user"> {
  reload: () => Promise<void>;
}

function Decision({ draft, may_review, may_edit, user, reload }: DecisionProps) {
  const [unsaved, setUnsaved] = useState(false);
  const shared = { draft, user, reload, unsaved };
  return (
    <>
      {may_review ? (
        <Review {...shared} />
      ) : (
        <p>{t("Your account may read drafts but not review them.")}</p>
      )}
      {may_edit && <EditText key={draft.seen} {...shared} setUnsaved={setUnsaved} />}
    </>
  );
}

/** Beside the decision, so that nobody approves a personal detail without knowing its state. */
function BeforeDeciding({ draft }: { draft: Draft }) {
  const { persona } = draft;
  const open = draft.sources.filter(({ verified }) => !verified);
  return (
    <div className="unconfirmed" data-unconfirmed={open.length}>
      <h2>{t("Before you decide")}</h2>
      <ul>
        {draft.preview && <li>{t("Internal preview: not a qualified lead.")}</li>}
        {draft.to_role ? (
          <li>{t("No {persona} is known there yet. Find the person first.", { persona })}</li>
        ) : (
          !draft.verified_buyer && (
            <li>{t("Nobody is confirmed as lunch buyer in the role {persona}.", { persona })}</li>
          )
        )}
        {open.map(({ field, value, certainty, source }, place) => (
          <li key={place}>
            {t("Not confirmed by a person:")} {plain(field)} <b>{plain(value)}</b> ({plain(certainty)}
            {source && (
              <>
                , <Source address={source} />
              </>
            )}
            )
          </li>
        ))}
        {draft.changed && (
          <li>{t("This text differs from the template, so somebody may have changed it. Check every statement in it.")}</li>
        )}
      </ul>
      {open.length === 0 && <p>{t("Every recorded detail is confirmed.")}</p>}
    </div>
  );
}

function Sources({ sources }: { sources: Fact[] }) {
  return (
    <table role="table">
      <caption className="hidden">{t("Where each statement comes from")}</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader" scope="col">{t("Fact")}</th>
          <th role="columnheader" scope="col">{t("Statement")}</th>
          <th role="columnheader" scope="col">{t("Certainty")}</th>
          <th role="columnheader" scope="col">{t("Source")}</th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {sources.map(({ field, value, certainty, source, note }, place) => (
          <tr role="row" key={place}>
            <th role="rowheader" scope="row">
              {plain(field)}
            </th>
            <td role="cell">{plain(value)}</td>
            <td role="cell" data-label={t("Certainty")}>
              {plain(certainty)}
            </td>
            <td role="cell" data-label={t("Source")}>
              {source ? <Source address={source} /> : note || t("No link on file")}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
