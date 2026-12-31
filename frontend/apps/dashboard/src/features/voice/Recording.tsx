import { useState } from "react";
import { t } from "../../language";

/** Loads the sound only after the click, because the page lists many calls. */
export function Recording({ url, call }: { url: string; call: number }) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  if (failed) {
    return <p role="alert">{t("The recording cannot be played. It may have been deleted.")}</p>;
  }
  if (!open) {
    return (
      <button
        type="button"
        aria-label={`${t("Play the recording")}: ${t("Call {number}", { number: call })}`}
        onClick={() => setOpen(true)}
      >
        {t("Play the recording")}
      </button>
    );
  }
  return (
    <audio
      controls
      autoPlay
      src={url}
      aria-label={t("Recording of call {number}", { number: call })}
      onError={() => setFailed(true)}
    />
  );
}
