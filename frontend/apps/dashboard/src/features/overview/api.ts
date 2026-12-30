// GET /api/v1/overview/, as documented in backend/app/api/v1/campaigns.py.

import type { Check } from "../../components/Checks";
import type { TopEmployer } from "../leads/api";
import type { Frame, Link } from "../staffApi";

export interface Employer extends TopEmployer {
  checks: Check[];
  evidence: string;
  missing: string;
  /** What a person still has to find out, in a few words. Empty for a run from before reasons were saved. */
  open: string[];
  /** null: this account may not open the run. */
  url: string | null;
}

interface CampaignBase {
  id: number;
  city: string;
  persona: string;
  notes: string[];
  employers: Employer[];
  /** false: no company is on file in any city. */
  research: boolean;
  forecast: { companies: number; target: number; spend: string } | null;
  links: {
    run: string | null;
    runs: string | null;
    /** The CSV of the run whose order this page shows. */
    export: string | null;
    drafts: string | null;
    campaign: string;
    launch_plan: string;
    refresh: string | null;
  };
}

export interface SavedCampaign extends CampaignBase {
  state: "completed";
  run_id: string;
  companies: number;
  ready: number;
  /** The other offices in the same order. */
  not_ready: number;
  /** Rows of the CSV behind `links.export`. */
  listed: number;
  qualified: number;
  drafts: number | null; // null if this person may not open drafts.
  /** The employers these drafts are for. */
  drafted: number | null;
  saved_at: string;
  synthetic: boolean;
}

export interface UnsavedCampaign extends CampaignBase {
  state: "no_saved_run";
}

export type Campaign = SavedCampaign | UnsavedCampaign;

export interface Engine {
  title: string;
  url: string;
  facts: { label: string; count: number }[];
  links: Link[];
}

export interface Overview extends Frame {
  may_see_campaigns: boolean;
  campaigns: Campaign[];
  engines: Engine[];
}
