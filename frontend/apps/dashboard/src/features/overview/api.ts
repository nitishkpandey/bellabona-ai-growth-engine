// GET /api/v1/overview/, as documented in backend/app/api/v1/campaigns.py.

export interface Link {
  label: string;
  url: string;
}

export interface Employer {
  id: number;
  name: string;
  rank: number;
  state: string;
  fit: string;
  evidence: string;
  missing: string;
  url: string;
}

interface CampaignBase {
  id: number;
  city: string;
  persona: string;
  notes: string[];
  employers: Employer[];
  forecast: { companies: number; target: number; spend: string } | null;
  links: {
    run: string | null;
    runs: string | null;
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
  qualified: number;
  drafts: number | null; // null if this person may not open drafts.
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

export interface Overview {
  user: string;
  sections: Link[];
  logout_url: string;
  may_see_campaigns: boolean;
  campaigns: Campaign[];
  engines: Engine[];
}

export type Problem = "signed_out" | "not_allowed" | "failed";

export class OverviewError extends Error {
  constructor(readonly problem: Problem) {
    super(problem);
  }
}

export async function fetchOverview(signal: AbortSignal): Promise<Overview> {
  const response = await fetch("/api/v1/overview/", {
    credentials: "same-origin",
    cache: "no-store",
    signal,
  });
  if (response.status === 401) throw new OverviewError("signed_out");
  if (response.status === 403) throw new OverviewError("not_allowed");
  if (!response.ok) throw new OverviewError("failed");
  const answer = (await response.json()) as Overview;
  if (![answer.sections, answer.campaigns, answer.engines].every(Array.isArray)) {
    throw new OverviewError("failed");
  }
  return answer;
}
