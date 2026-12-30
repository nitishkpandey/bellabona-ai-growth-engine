// GET /api/v1/creatives/ and below, as documented in backend/app/api/v1/creatives.py.
import type { Frame } from "../staffApi";

export interface AdRow {
  id: number;
  creative_id: string;
  hook: string;
  angle: string;
  language: "de" | "en";
  persona: string;
  format: string;
  platform: string;
  released: { by: string; at: string } | null;
  pictures: string[];
  videos: string[];
  /** Current calculator requests through this ad. null: not visible to this account. */
  requests?: number | null;
}

const NAMES: Record<string, string> = {
  static: "Picture",
  carousel: "Carousel",
  video: "Video",
  meta: "Meta",
  linkedin: "LinkedIn",
};

/** The kinds of ads come as saved words. On German pages they arrive translated. */
export const shown = (kind: string) => NAMES[kind] ?? kind;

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
  missing_files: boolean;
  brief: BriefRow[];
  /** What was changed against the parent, and why. Empty for a first ad. */
  experiment: BriefRow[];
  texts_to_check: string[];
  /** null: this account may not see results, or they cannot be judged (`results_problem`). */
  results: AdResult[] | null;
  results_problem: string;
  parent: { id: number; creative_id: string } | null;
  /** The same ad in the other language. */
  translation: { id: number; language: "de" | "en" } | null;
}

export interface AdsAnswer extends Frame {
  creatives: AdRow[];
}

export interface AdAnswer extends Frame {
  may_release: boolean;
  creative: Ad;
}
