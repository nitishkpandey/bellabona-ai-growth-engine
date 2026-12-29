// What all staff endpoints share: backend/app/api/v1/staff.py.

export interface Link {
  label: string;
  url: string;
}

export interface Frame {
  user: string;
  sections: Link[];
  logout_url: string;
}

export type Problem = "signed_out" | "not_allowed" | "not_found" | "failed";

export class AnswerError extends Error {
  constructor(readonly problem: Problem) {
    super(problem);
  }
}

const PROBLEMS: Record<number, Problem> = {
  401: "signed_out",
  403: "not_allowed",
  404: "not_found",
};

/** `list` names a list the answer must have, so that another page's JSON is not taken for it. */
export async function ask<T extends Frame>(
  url: string,
  list: keyof T,
  signal: AbortSignal,
): Promise<T> {
  const response = await fetch(url, { credentials: "same-origin", cache: "no-store", signal });
  if (!response.ok) throw new AnswerError(PROBLEMS[response.status] ?? "failed");
  const answer = (await response.json()) as T;
  if (!Array.isArray(answer.sections) || !(list in answer)) throw new AnswerError("failed");
  return answer;
}
