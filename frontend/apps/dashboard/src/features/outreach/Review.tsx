import { useState } from "react";

import { currentToken } from "../../components/StaffForm";
import type { Draft } from "./api";

const PATIENCE_MS = 20_000;

interface Result {
  text: string;
  saved?: "approved" | "rejected";
  signedOut?: boolean;
}

interface Props {
  draft: Draft;
  user: string;
  reload: () => Promise<void>;
}

/**
 * The decision counts for the text and the account that are on screen: `seen` and `user`.
 * Afterwards the page asks the server again how the draft stands.
 */
export function Review({ draft, user, reload }: Props) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);

  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    setResult(null);
    const answer = await send(draft, user, decision);
    setResult(answer);
    // Signed out: asking again would take this page, and the message, away.
    if (!answer.signedOut) await reload();
    setBusy(false);
  }

  // A saved decision is only reported while the draft still stands that way.
  const told = result && (!result.saved || result.saved === draft.status) ? result.text : "";

  return (
    <div className="review">
      {draft.status !== "approved" && (
        <button type="button" className="main" disabled={busy} onClick={() => decide("approve")}>
          Approve this text
        </button>
      )}
      {draft.status !== "rejected" && (
        <button type="button" disabled={busy} onClick={() => decide("reject")}>
          Reject this text
        </button>
      )}
      <p role="status">{told || "Approving marks the text as read. It sends nothing."}</p>
    </div>
  );
}

async function send(draft: Draft, user: string, decision: "approve" | "reject"): Promise<Result> {
  try {
    const response = await fetch(`/api/v1/outreach/${draft.id}/review/`, {
      method: "POST",
      signal: AbortSignal.timeout(PATIENCE_MS),
      credentials: "same-origin",
      headers: { "X-CSRFToken": currentToken() },
      body: new URLSearchParams({ decision, seen: draft.seen, user }),
    });
    if (response.ok) {
      return decision === "approve"
        ? { text: "Approved. Nothing was sent.", saved: "approved" }
        : { text: "Rejected.", saved: "rejected" };
    }
    const { error } = (await response.json()) as { error: string };
    return { text: `Nothing was saved. ${error}`, signedOut: response.status === 401 };
  } catch {
    // The connection broke, perhaps after the server had saved it.
    return { text: "No clear answer came back. Check the state above before you decide again." };
  }
}
