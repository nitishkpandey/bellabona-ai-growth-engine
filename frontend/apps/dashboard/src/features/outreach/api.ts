// GET /api/v1/outreach/ and below, as documented in backend/app/api/v1/outreach.py.
import type { Frame } from "../staffApi";

export interface DraftRow {
  id: number;
  channel: string;
  step: number;
  timing: string;
  subject: string;
  status: string;
}

export interface Sequence {
  employer: string;
  city: string;
  persona: string;
  preview: boolean;
  synthetic: boolean;
  drafts: DraftRow[];
}

export interface Source {
  field: string;
  value: string;
  certainty: string;
  source: string | null;
  note: string;
}

export interface Draft extends DraftRow {
  body: string;
  seen: string;
  employer: string;
  site: number;
  city: string;
  persona: string;
  preview: boolean;
  verified_buyer: boolean;
  synthetic: boolean;
  reviewed_by: string | null;
  reviewed_at: string | null;
  sources: Source[];
  links: { employer: string | null; record: string };
}

export interface SequencesAnswer extends Frame {
  total: number;
  all_records: string;
  sequences: Sequence[];
}

export interface DraftAnswer extends Frame {
  may_review: boolean;
  sequence: DraftRow[];
  draft: Draft;
}

const CHANNELS: Record<string, string> = { email: "Email", linkedin: "LinkedIn message" };
const STATUSES: Record<string, string> = {
  pending: "Needs review",
  approved: "Approved (not sent)",
  rejected: "Rejected",
};

export const draftName = ({ channel, step }: DraftRow) => `${CHANNELS[channel] ?? channel} ${step}`;
export const statusName = (status: string) => STATUSES[status] ?? status;
