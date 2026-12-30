// GET /api/v1/inbound/, as documented in backend/app/api/v1/inbound.py.
import type { Frame } from "../staffApi";

export interface Task {
  id: number;
  title: string;
  status: "open" | "done";
}

export interface CalculatorRequest {
  id: number;
  company: string;
  name: string;
  email: string;
  headcount: number;
  creative_id: string;
  created_at: string;
  delete_on: string;
  /** null: none on file, or this account may not see them (`may_see_tasks`). */
  task: Task | null;
}

export interface RequestsOfAd {
  /** The ad in the visitor's link. Empty: the visitor came without one. */
  creative_id: string;
  requests: number;
  /** null: no such ad is on file, or this account may not see ads. */
  ad: { id: number; hook: string; language: "de" | "en" } | null;
}

export interface InboundAnswer extends Frame {
  total: number;
  calculator_url: string | null;
  may_see_tasks: boolean;
  may_follow_up: boolean;
  may_delete: boolean;
  may_see_ads: boolean;
  requests: CalculatorRequest[];
  /** All current requests, not only the newest. The most first. */
  ads: RequestsOfAd[];
}
