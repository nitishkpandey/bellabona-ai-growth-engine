import { useState } from "react";

import { change } from "../features/staffApi";
import { t } from "../language";

interface Props {
  /** What the first button says. The second one says it again and does it. */
  action: string;
  warning: string;
  url: string;
  user: string;
  reload: () => Promise<void>;
}

/** Something that cannot be taken back needs two clicks. */
export function Confirmed({ action, warning, url, user, reload }: Props) {
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function go() {
    setBusy(true);
    const answer = await change(url, { user });
    if (!answer.signedOut) await reload();
    setProblem(answer.problem);
    setBusy(false);
    setAsked(false);
  }

  if (!asked) {
    return (
      <>
        <button type="button" onClick={() => setAsked(true)}>
          {action}
        </button>
        <span role="status">{problem}</span>
      </>
    );
  }
  return (
    <div className="review">
      <p>{warning}</p>
      <button type="button" className="main" disabled={busy} onClick={go}>
        {action}
      </button>
      <button type="button" disabled={busy} onClick={() => setAsked(false)}>
        {t("Cancel")}
      </button>
    </div>
  );
}
