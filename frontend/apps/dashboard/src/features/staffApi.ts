// What all staff endpoints share: backend/app/api/v1/staff.py.

import { t } from "../language";

/** The same keys as in backend/planning/navigation.py. */
export type Section = "overview" | "leads" | "outreach" | "voice" | "creatives" | "inbound";

export interface Link {
  label: string;
  url: string;
}

export interface Frame {
  user: string;
  /** What to call this person. `user` is the account. */
  name: string;
  sections: (Link & { key: Section })[];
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

const PATIENCE_MS = 20_000;

/** The token of the present session. It changes when somebody signs in again elsewhere. */
export function currentToken(): string {
  return /(?:^|; )csrftoken=([^;]*)/.exec(document.cookie)?.[1] ?? "";
}

/** One change on the server. `problem` is empty only if the server confirmed it. */
export async function change(
  url: string,
  fields: Record<string, string> | URLSearchParams,
): Promise<{ problem: string; signedOut: boolean }> {
  try {
    const response = await fetch(url, {
      method: "POST",
      signal: AbortSignal.timeout(PATIENCE_MS),
      credentials: "same-origin",
      headers: { "X-CSRFToken": currentToken() },
      body: new URLSearchParams(fields),
    });
    if (response.ok) return { problem: "", signedOut: false };
    const { error } = (await response.json()) as { error: string };
    return { problem: `${t("Nothing was saved.")} ${error}`, signedOut: response.status === 401 };
  } catch {
    // The connection broke, perhaps after the server had saved it.
    const problem = t("No clear answer came back. Check the state above before you decide again.");
    return { problem, signedOut: false };
  }
}
