// GET /api/v1/voice/, as documented in backend/app/api/v1/voice.py.
import type { Frame } from "../staffApi";

export interface Call {
  id: number;
  company: string;
  language: "de" | "en";
  outcome: string;
  next_action: string;
  summary: string;
  created_at: string;
  booked_for: string | null;
  links: { talk: string | null; record: string };
}

export interface Start {
  id: number;
  city: string;
  persona: string;
  url: string;
}

export interface CallsAnswer extends Frame {
  total: number;
  all_records: string;
  calls: Call[];
  start: Start[];
}
