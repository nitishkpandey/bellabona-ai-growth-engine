import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { t } from "../../language";
import { change } from "../staffApi";
import type { Draft } from "./api";

interface Props {
  draft: Draft;
  user: string;
  reload: () => Promise<void>;
  unsaved: boolean;
  setUnsaved: (unsaved: boolean) => void;
}

const lines = (text: string) => text.replaceAll("\r\n", "\n");

export function EditText({ draft, user, reload, unsaved, setUnsaved }: Props) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => () => setUnsaved(false), [setUnsaved]); // With this form, its text is gone.

  function compare(event: FormEvent<HTMLFormElement>) {
    const typed = new FormData(event.currentTarget);
    const subject = String(typed.get("subject") ?? draft.subject);
    const same = subject === draft.subject && lines(String(typed.get("body"))) === lines(draft.body);
    setUnsaved(!same);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const typed = new FormData(event.currentTarget);
    setBusy(true);
    setProblem("");
    const answer = await change(`/api/v1/outreach/${draft.id}/text/`, {
      subject: String(typed.get("subject") ?? ""),
      body: String(typed.get("body")),
      seen: draft.seen,
      user,
    });
    if (!answer.problem) return reload(); // The page then shows the new text and closes this form.
    setProblem(answer.problem); // What was typed stays.
    setBusy(false);
  }

  return (
    <details>
      <summary>{t("Change the text")}</summary>
      <form className="edit" onSubmit={save} onInput={compare} onReset={() => setUnsaved(false)}>
        {draft.channel === "email" && (
          <label className="field">
            <span>{t("Subject")}</span>
            <input name="subject" lang="de" required defaultValue={draft.subject} />
          </label>
        )}
        <label className="field">
          <span>{t("Message")}</span>
          <textarea name="body" lang="de" required rows={12} defaultValue={draft.body} />
        </label>
        <div className="review">
          <button disabled={busy}>{t("Save the text")}</button>
          {unsaved && (
            <button type="reset" disabled={busy}>
              {t("Undo the change")}
            </button>
          )}
          <p role="status">{problem || t("A changed text needs a new review.")}</p>
        </div>
      </form>
    </details>
  );
}
