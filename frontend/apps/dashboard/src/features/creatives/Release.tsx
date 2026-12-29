import { useState } from "react";

import { t } from "../../language";
import { change } from "../staffApi";
import type { Ad } from "./api";

interface Props {
  ad: Ad;
  user: string;
  reload: () => Promise<void>;
}

/** A release cannot be taken back, so the person first confirms what it means. */
export function Release({ ad, user, reload }: Props) {
  const [read, setRead] = useState(false);
  const [busy, setBusy] = useState(false);
  const [told, setTold] = useState("");
  const [saved, setSaved] = useState(false);

  async function release() {
    setBusy(true);
    setTold("");
    const { problem, signedOut } = await change(`/api/v1/creatives/${ad.id}/release/`, { user });
    setSaved(!problem);
    if (!signedOut) await reload();
    setTold(problem); // It refers to the state above, so that has to be current.
    setBusy(false);
  }

  // Said here too, in case the page cannot be loaded again.
  if (saved) return <p role="status">{t("Released. Nothing was published.")}</p>;
  return (
    <div className="release">
      <label>
        <input type="checkbox" checked={read} onChange={(event) => setRead(event.target.checked)} />
        {t("I read every text of {name} and every claim is true.", { name: ad.creative_id })}
      </label>
      <button type="button" className="main" disabled={!read || busy} onClick={release}>
        {t("Release this ad")}
      </button>
      <p role="status">{told || t("This cannot be taken back. Nothing is published.")}</p>
    </div>
  );
}
