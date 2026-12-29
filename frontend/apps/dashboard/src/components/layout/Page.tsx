import { useEffect } from "react";
import type { ReactNode } from "react";

import type { Frame, Problem, Section } from "../../features/staffApi";
import { useAnswer } from "../../hooks/useAnswer";
import { clock, t, useLanguage } from "../../language";
import type { Text } from "../../language";
import { StaffForm } from "../StaffForm";
import { Messages } from "./Messages";
import { Shell } from "./Shell";

interface Props<T> {
  section: Section;
  url: string;
  list: keyof T;
  title: (answer: T) => string;
  children: (answer: T, reload: () => Promise<void>) => ReactNode;
}

/** One page around one answer: loading, failure, missing access, and how old the facts are. */
export function Page<T extends Frame>({ section, url, list, title, children }: Props<T>) {
  const language = useLanguage();
  const { answer, checkedAt, problem, reload } = useAnswer<T>(url, list, language);
  const name = answer ? title(answer) : t(NAMES[section]);

  useEffect(() => {
    document.title = `${name} | ${t("Growth engine CRM")}`;
  }, [name, language]);

  return (
    <Shell frame={answer} section={section}>
      <Messages />
      {!answer && !problem && (
        <p className="empty" role="status">
          {t("Loading…")}
        </p>
      )}
      {!answer && problem && <NoAnswer problem={problem} reload={reload} />}
      {answer && problem && (
        <div className="problem" role="alert">
          <p>
            {t("This page could not be checked. It shows what was there at {time} and may have changed.", {
              time: clock(checkedAt),
            })}
          </p>
          <button type="button" onClick={reload}>
            {t("Try again")}
          </button>
        </div>
      )}
      {answer && children(answer, reload)}
      {answer && !problem && (
        <p className="checked" role="status" data-status>
          {t("Checked at {time}.", { time: clock(checkedAt) })}
        </p>
      )}
    </Shell>
  );
}

const NAMES: Record<Section, Text> = {
  overview: "Overview",
  leads: "Leads",
  outreach: "Outreach",
  voice: "Voice",
  creatives: "Creatives",
  inbound: "Inbound",
};

const TEXTS: Record<Problem, [Text, Text]> = {
  failed: [
    "This page could not be loaded",
    "Check that the app is still running in your terminal, then try again.",
  ],
  not_found: ["This does not exist", "The address may be incomplete, or belong to another database."],
  signed_out: ["You are signed out", "Sign in again to see this page."],
  not_allowed: [
    "Your account may not open this page",
    "Ask an administrator for the right, or sign out and use another account.",
  ],
};

function NoAnswer({ problem, reload }: { problem: Problem; reload: () => void }) {
  const [heading, advice] = TEXTS[problem];
  const back = encodeURIComponent(window.location.pathname + window.location.search);
  return (
    <section className="empty" role="alert">
      <h1>{t(heading)}</h1>
      <p>{t(advice)}</p>
      {problem === "failed" && (
        <button type="button" className="main" onClick={reload}>
          {t("Try again")}
        </button>
      )}
      {problem === "not_found" && (
        <a className="main" href="/dashboard/">
          {t("Open the overview")}
        </a>
      )}
      {problem === "not_allowed" && (
        <StaffForm action="/admin/logout/">
          <button className="main">{t("Sign out")}</button>
        </StaffForm>
      )}
      {problem === "signed_out" && (
        <a className="main" href={`/admin/login/?next=${back}`}>
          {t("Sign in")}
        </a>
      )}
    </section>
  );
}
