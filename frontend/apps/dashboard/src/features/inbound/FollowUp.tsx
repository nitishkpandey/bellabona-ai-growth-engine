import { useState } from "react";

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
    setProblem(answer.problem);
    if (!answer.signedOut) await reload();
    setBusy(false);
  }

  return (
    <>
      <b data-task={task.status}>{done ? "Done" : "Open"}</b>
      <small>{task.title}</small>
      {mayChange && (
        <button
          type="button"
          disabled={busy}
          onClick={turn}
          aria-label={`${done ? "Open again" : "Mark as done"}: ${company}`}
        >
          {done ? "Open again" : "Mark as done"}
        </button>
      )}
      <span role="status">{problem}</span>
    </>
  );
}
