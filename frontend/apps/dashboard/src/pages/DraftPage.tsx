import { useState } from "react";

import { Page } from "../components/layout/Page";
import { Source } from "../components/Source";
import { Synthetic } from "../components/Synthetic";
import type { DraftAnswer, Source as Fact } from "../features/outreach/api";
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
          {(draft.preview || draft.to_role) && (
            <p className="note">
              {draft.preview && t("Internal preview only: this company is not a qualified lead.")}{" "}
              {draft.to_role && t("Written to the role: no person who works as {persona} is known at this company yet. Somebody has to find the right person first.", {
                persona: draft.persona,
              })}
            </p>
          )}
          <article className="letter" lang="de">
            {draft.subject && <h2>{draft.subject}</h2>}
            <p>{draft.body}</p>
          </article>
          <Unconfirmed sources={draft.sources} buyer={draft.verified_buyer} persona={draft.persona} />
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
function Unconfirmed(props: { sources: Fact[]; buyer: boolean; persona: string }) {
  const open = props.sources.filter(({ verified }) => !verified);
  return (
    <div className="unconfirmed" data-unconfirmed={open.length}>
      <h2>{t("Before you decide")}</h2>
      {open.length === 0 && <p>{t("Every recorded detail is confirmed.")}</p>}
      {open.length > 0 && (
        <>
          <p>{t("No person has confirmed these details about the employer:")}</p>
          <ul>
            {open.map(({ field, value, certainty, source }, place) => (
              <li key={place}>
                {plain(field)}: <b>{plain(value)}</b> ({plain(certainty)}
                {source && (
                  <>
                    , <Source address={source} />
                  </>
                )}
                )
              </li>
            ))}
          </ul>
        </>
      )}
      <p>{t("This covers the generated text. What somebody changed by hand needs your own check.")}</p>
      <p>
        {t("Verified buyer for {persona}: {answer}.", {
          persona: props.persona,
          answer: props.buyer ? t("yes") : t("no"),
        })}
      </p>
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
