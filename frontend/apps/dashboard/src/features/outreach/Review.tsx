import { useState } from "react";

import { t } from "../../language";
import type { Text } from "../../language";
import { change } from "../staffApi";
import { draftUrl } from "../../routes/route";
import { draftName } from "./api";
import type { Draft, DraftAnswer } from "./api";

const RESULTS: Record<string, Text> = {
  approved: "Approved. Nothing was sent.",
  rejected: "Rejected.",
};

interface Props {
  draft: Draft;
  next: DraftAnswer["next"];
  user: string;
  reload: () => Promise<void>;
  /** The text on screen differs from the saved one, so a decision would be about another text. */
  unsaved: boolean;
}

/**
 * The decision counts for the text and the account that are on screen: `seen` and `user`.
 * Afterwards the page asks the server again how the draft stands.
 */
export function Review({ draft, next, user, reload, unsaved }: Props) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState("");
  const [problem, setProblem] = useState("");

  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    setSaved("");
    setProblem("");
    const url = `/api/v1/outreach/${draft.id}/review/`;
    const answer = await change(url, { decision, seen: draft.seen, user });
    if (!answer.problem) setSaved(decision === "approve" ? "approved" : "rejected");
    // Signed out: asking again would take this page, and the message, away.
    if (!answer.signedOut) await reload();
    setProblem(answer.problem); // It refers to the state above, so that has to be current.
    setBusy(false);
  }

  // A saved decision is only reported while the draft still stands that way.
  const result = saved === draft.status ? RESULTS[saved] : undefined;
  const told = unsaved
    ? t("You changed the text but did not save it. Save it or undo the change before you decide.")
    : result
      ? t(result)
      : problem;

  return (
    <div className="review">
      {draft.status !== "approved" && (
        <button type="button" className="main" disabled={busy || unsaved} onClick={() => decide("approve")}>
          {t("Approve this text")}
        </button>
      )}
      {draft.status !== "rejected" && (
        <button type="button" disabled={busy || unsaved} onClick={() => decide("reject")}>
          {t("Reject this text")}
        </button>
      )}
      {next && !busy && !unsaved && (
        <a className={draft.status === "pending" ? "second" : "main"} href={draftUrl(next.id)}>
          {t("Next message")}
        </a>
      )}
      <p role="status">{told || t("Approving marks the text as read. It sends nothing.")}</p>
      <small>
        {next
          ? `${t("Next: {draft}, {employer}", {
              draft: draftName(next),
              employer: next.employer,
            })}${next.rank === null ? "" : ` (${t("no. {rank}", { rank: next.rank })})`}`
          : t("No other message of this run is open.")}
      </small>
    </div>
  );
}
