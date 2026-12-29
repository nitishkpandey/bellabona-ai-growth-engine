import { Checks } from "../components/Checks";
import { Page } from "../components/layout/Page";
import { Synthetic } from "../components/Synthetic";
import type { EmployerAnswer, EmployerFacts, Run } from "../features/leads/api";
import { EvidenceTable } from "../features/leads/EvidenceTable";
import { stateName } from "../features/leads/states";
import { plain } from "../features/leads/plain";
import { number, savedAt, t } from "../language";
import type { Text } from "../language";
import { runUrl } from "../routes/route";

export function EmployerPage({ run: runId, employer: id }: { run: string; employer: string }) {
  return (
    <Page<EmployerAnswer>
      section="leads"
      url={`/api/v1/leads/${runId}/${id}/`}
      list="employer"
      title={({ employer }) => employer.name}
    >
      {({ run, employer }) => (
        <>
          <p className="path">
            <a href={runUrl(run.id)}>
              {t("Back to {target}", { target: `${run.city}, ${run.persona}` })}
            </a>
          </p>
          <h1>{employer.name}</h1>
          <p className="intro">
            {[employer.address, employer.industry].filter(Boolean).join(", ")}.{" "}
            {t("As saved on {time}.", { time: savedAt(run.saved_at) })}
          </p>
          {run.synthetic && <Synthetic />}
          <p className="actions">
            {employer.links.drafts && employer.drafts !== null && employer.drafts > 0 && (
              <a className="main" href={employer.links.drafts}>
                {t("Open the drafts for {persona} ({number})", {
                  persona: run.persona,
                  number: employer.drafts,
                })}
              </a>
            )}
            {employer.drafts === 0 && (
              <span>{t("No drafts for {persona}.", { persona: run.persona })}</span>
            )}
            {employer.links.company && (
              <a href={employer.links.company}>
                {t("Company record")}
                {employer.contacts !== null &&
                  ` (${t("contacts on file: {number}", { number: employer.contacts })})`}
              </a>
            )}
            <a href={employer.links.record}>{t("This result in the CRM tables")}</a>
          </p>
          <div className="questions">
            <Research employer={employer} run={run} />
            <Qualification employer={employer} />
          </div>
          <EvidenceTable evidence={employer.evidence} />
        </>
      )}
    </Page>
  );
}

function Research({ employer, run }: { employer: EmployerFacts; run: Run }) {
  const { research, state, missing } = employer;
  return (
    <section data-state={state}>
      <h2>{t("Ready to prepare outreach?")}</h2>
      <p className="verdict state">{stateName(state, run.ranked)}</p>
      <p>{t("An estimate from public sources. It only decides whom to research first.")}</p>
      {research && (
        <>
          <h3>{t("Why it is in place {rank}", { rank: research.rank })}</h3>
          <Parts text={research.reasons} none="No reason recorded" />
          <h3>{t("Missing facts")}</h3>
          <Parts text={missing ?? ""} none="None" />
          <h3>{t("Fit for {persona}", { persona: run.persona })}</h3>
          <Checks checks={research.checks} />
          <details>
            <summary>{t("How the place was estimated")}</summary>
            <p>
              {t("{points} research points", { points: number(research.points) })}
              {research.tied > 1 &&
                `, ${t("the same as {number} others", { number: research.tied - 1 })}`}
              . {research.evidence}
            </p>
          </details>
        </>
      )}
    </section>
  );
}

// What the reasons mean depends on the official rules: backend/engines/lead_engine/scoring.py.
const REASONS: Record<string, Text> = {
  eligible: "The place fits",
  review: "Open questions",
  exclude: "Why it is excluded",
};

function Qualification({ employer }: { employer: EmployerFacts }) {
  return (
    <section>
      <h2>{t("A qualified lead?")}</h2>
      <p className="verdict">{employer.qualified ? t("Yes") : t("No")}</p>
      <p>
        {t(
          "Counts only facts that a person has confirmed, a verified buyer and real interest. Score: {score} of 100.",
          { score: number(employer.score) },
        )}
      </p>
      {employer.eligibility_reasons.length > 0 && (
        <>
          <h3>{t(REASONS[employer.eligibility] ?? "Reasons")}</h3>
          <ul>
            {employer.eligibility_reasons.map((reason) => (
              <li key={reason}>{plain(reason)}</li>
            ))}
          </ul>
        </>
      )}
      <details>
        <summary>{t("Points and reasons")}</summary>
        <ul>
          {employer.factors.map(({ factor, points, max, reason }) => (
            <li key={factor}>
              <b>
                {plain(factor)}:{" "}
                {t("{points} of {max}", { points: number(points), max: number(max) })}
              </b>{" "}
              {plain(reason)}
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}

/** The backend joins such lists with semicolons. */
function Parts({ text, none }: { text: string; none: Text }) {
  const parts = text.split("; ").filter(Boolean);
  if (parts.length === 0) return <p>{t(none)}</p>;
  return (
    <ul>
      {parts.map((part) => (
        <li key={part}>{plain(part)}</li>
      ))}
    </ul>
  );
}
