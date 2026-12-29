// GET /api/v1/leads/ and below, as documented in backend/app/api/v1/leads.py. A value is null
// where this person may not see it, or where the run has none.
import type { Check } from "../../components/Checks";
import type { Frame } from "../staffApi";

export interface Run {
  id: string;
  city: string;
  persona: string;
  campaign: number;
  saved_at: string;
  synthetic: boolean | null;
  ranked: boolean | null;
  companies: number | null;
  ready: number | null;
  qualified: number | null;
  drafts: number | null;
  approved: number | null;
  links: { drafts: string | null; export: string | null };
}

export interface EmployerRow {
  id: number;
  name: string;
  address: string;
  state: string | null;
  missing: string | null;
  qualified: boolean;
}

export interface Evidence {
  field: string;
  value: string;
  scope: string;
  /** True for a fact about the city or the company, not about this place. */
  elsewhere: boolean;
  confidence: string;
  source: string | null;
  checked_on: string | null;
  event_date: string | null;
}

export interface Contact {
  id: number;
  name: string;
  role: string;
  confirmed: boolean;
  source: string | null;
  checked_on: string;
}

export interface EmployerFacts extends EmployerRow {
  industry: string;
  eligibility: string;
  eligibility_reasons: string[];
  score: number;
  factors: { factor: string; points: number; max: number; reason: string }[];
  evidence: Evidence[];
  research: {
    rank: number;
    points: number;
    tied: number;
    checks: Check[];
    evidence: string;
    reasons: string;
  } | null;
  drafts: number | null;
  contacts: Contact[] | null;
  links: { drafts: string | null };
}

export interface RunsAnswer extends Frame {
  total: number;
  runs: Run[];
}

export interface RunAnswer extends Frame {
  run: Run;
  warning: string;
  settings: { name: string; value: string }[];
  employers: EmployerRow[];
}

export interface EmployerAnswer extends Frame {
  may_erase: boolean;
  run: Run;
  employer: EmployerFacts;
}
