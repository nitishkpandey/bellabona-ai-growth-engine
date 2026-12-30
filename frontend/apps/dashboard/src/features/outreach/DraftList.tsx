import { draftUrl } from "../../routes/route";
import type { DraftRow } from "./api";
import { draftName, statusName, timingName } from "./api";

/** The messages of one sequence. `current` is the one that is open. */
export function DraftList({ drafts, current }: { drafts: DraftRow[]; current?: number }) {
  return (
    <ul className="drafts">
      {drafts.map((draft) => (
        <li key={draft.id} data-decision={draft.status}>
          <a href={draftUrl(draft.id)} aria-current={draft.id === current ? "page" : undefined}>
            {draftName(draft)}
          </a>
          <span>{timingName(draft.timing)}</span>
          <span lang={draft.english ? "en" : "de"}>
            {draft.english || draft.subject || draft.begins}
          </span>
          <b>{statusName(draft.status)}</b>
        </li>
      ))}
    </ul>
  );
}
