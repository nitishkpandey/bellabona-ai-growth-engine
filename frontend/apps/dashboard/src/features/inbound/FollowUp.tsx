import { useState } from "react";

import { t } from "../../language";
import { change } from "../staffApi";
import type { Task } from "./api";

interface Props {
  task: Task;
  company: string;
  user: string;
  mayChange: boolean;
  reload: () => Promise<void>;
}

export function FollowUp({ task, company, user, mayChange, reload }: Props) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const done = task.status === "done";

  async function turn() {
    setBusy(true);
    setProblem("");
    const status = done ? "open" : "done";
    const answer = await change(`/api/v1/inbound/tasks/${task.id}/`, { status, user });
    if (!answer.signedOut) await reload();
    setProblem(answer.problem); // It refers to the state above, so that has to be current.
    setBusy(false);
  }

  return (
    <>
      <b data-task={task.status}>{done ? t("Done") : t("Open")}</b>
      <small>{task.title}</small>
      {mayChange && (
        <button
          type="button"
          disabled={busy}
          onClick={turn}
          aria-label={`${done ? t("Open again") : t("Mark as done")}: ${company}`}
        >
          {done ? t("Open again") : t("Mark as done")}
        </button>
      )}
      <span role="status">{problem}</span>
    </>
  );
}
