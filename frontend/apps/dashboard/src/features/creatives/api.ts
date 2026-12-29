// GET /api/v1/creatives/ and below, as documented in backend/app/api/v1/creatives.py.
import type { Frame } from "../staffApi";

export interface AdRow {
  id: number;
  creative_id: string;
  hook: string;
  angle: string;
  /** One of the invented examples of the demo, not of the launch batch. */
  demo: boolean;
  persona: string;
  format: string;
  platform: string;
  released: { by: string; at: string } | null;
  pictures: string[];
}

export interface AdResult {
  source: string;
  simulated: boolean;
  note: string;
  impressions: number;
  clicks: number | null;
  leads: number | null;
  recommendation: string;
  reason: string;
}

export interface BriefRow {
  name: string;
  texts: string[];
}

export interface Ad extends AdRow {
  variant_id: string;
  videos: string[];
  missing_files: boolean;
  brief: BriefRow[];
  /** What was changed against the parent, and why. Empty for a first ad. */
  experiment: BriefRow[];
  texts_to_check: string[];
  /** null: this account may not see results, or they cannot be judged (`results_problem`). */
  results: AdResult[] | null;
  results_problem: string;
  parent: { id: number; creative_id: string } | null;
  record: string;
}

export interface AdsAnswer extends Frame {
  creatives: AdRow[];
}

export interface AdAnswer extends Frame {
  may_release: boolean;
  creative: Ad;
}
