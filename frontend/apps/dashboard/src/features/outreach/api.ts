// GET /api/v1/outreach/ and below, as documented in backend/app/api/v1/outreach.py.
import { t } from "../../language";
import type { Text } from "../../language";
import type { Frame } from "../staffApi";

export interface DraftRow {
  id: number;
  channel: string;
  step: number;
  timing: string;
  subject: string;
  /** The first words of a message without a subject. */
  begins: string;
  /** The same in English, on an English page and while the text is that of the template. */
  english: string | null;
  status: string;
}

export interface Sequence {
  employer: string;
  /** The place in the saved order, only when the page shows one run. */
  rank: number | null;
  city: string;
  persona: string;
  preview: boolean;
  /** Nobody with this role is known there, so somebody has to find the person first. */
  to_role: boolean;
  synthetic: boolean;
  drafts: DraftRow[];
}

export interface Source {
  field: string;
  value: string;
  certainty: string;
  /** False for a fact about the employer that no person has confirmed. */
  verified: boolean;
  source: string | null;
  note: string;
}

export interface Draft extends DraftRow {
  body: string;
  /** For reading only. The German text is the one that is reviewed. */
  translation: { subject: string; body: string } | null;
  /** Somebody changed the generated text. */
  changed: boolean;
  seen: string;
  employer: string;
  site: number;
  city: string;
  persona: string;
  preview: boolean;
  to_role: boolean;
  /** Name and role, read live. The saved text holds no name, so an erased person is gone. */
  recipient: string | null;
  /** The name for the first line, also read live. */
  greeting: string | null;
  verified_buyer: boolean;
  synthetic: boolean;
  reviewed_by: string | null;
  reviewed_at: string | null;
  sources: Source[];
  links: { employer: string | null };
}

export interface SequencesAnswer extends Frame {
  total: number;
  sequences: Sequence[];
  /** Employers among the first ten of the run that have no draft in it. */
  without_drafts: { rank: number; employer: string; reason: string }[];
  /** For one run: the newest run with drafts for each persona in its city. */
  choices: { persona: string; run: string; open: boolean }[];
  /** The campaign's city, if it has no drafts and the page shows another city's. */
  instead_of: string | null;
}

export interface DraftAnswer extends Frame {
  may_review: boolean;
  may_edit: boolean;
  sequence: DraftRow[];
  /** The next message of the run that still needs a decision. */
  next: (Pick<DraftRow, "id" | "channel" | "step"> & { employer: string; rank: number | null }) | null;
  draft: Draft;
}

const CHANNELS: Record<string, Text> = { email: "Email", linkedin: "LinkedIn message" };
const STATUSES: Record<string, Text> = {
  pending: "Needs review",
  approved: "Approved (not sent)",
  rejected: "Rejected",
};

export const draftName = ({ channel, step }: Pick<DraftRow, "channel" | "step">) => `${CHANNELS[channel] ? t(CHANNELS[channel]) : channel} ${step}`;
export const statusName = (status: string) => (STATUSES[status] ? t(STATUSES[status]) : status);

/** The approved copy names its days in German: "Tag 5, nur ohne Antwort". */
export function timingName(timing: string): string {
  const [, day, unanswered] = /^Tag (\d+)(, nur ohne Antwort)?$/.exec(timing) ?? [];
  if (!day) return timing;
  return unanswered ? t("Day {day}, only without a reply", { day }) : t("Day {day}", { day });
}
