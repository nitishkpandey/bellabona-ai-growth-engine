// GET /api/v1/voice/, as documented in backend/app/api/v1/voice.py.
import type { Frame } from "../staffApi";

export interface Call {
  id: number;
  company: string;
  /** The ranked employer it prepares for. Null without one, or if this person may not see it. */
  practises: { name: string; url: string } | null;
  language: "de" | "en";
  outcome: string;
  next_action: string;
  summary: string;
  created_at: string;
  booked_for: string | null;
  /** Where a finished call can be heard. Null if there is no sound, or this person may not. */
  recording: string | null;
  links: { talk: string | null };
}

export interface Start {
  id: number;
  city: string;
  persona: string;
  url: string;
}

export interface CallsAnswer extends Frame {
  total: number;
  calls: Call[];
  start: Start[];
}
