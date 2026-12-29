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
  record: string;
}

export interface InboundAnswer extends Frame {
  total: number;
  all_records: string;
  calculator_url: string | null;
  may_see_tasks: boolean;
  may_follow_up: boolean;
  requests: CalculatorRequest[];
}
