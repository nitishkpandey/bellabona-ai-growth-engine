import { Checks } from "../components/Checks";
import { Page } from "../components/layout/Page";
import { Synthetic } from "../components/Synthetic";
import type { EmployerAnswer, EmployerFacts, Run } from "../features/leads/api";
import { Contacts } from "../features/leads/Contacts";
import { EvidenceTable } from "../features/leads/EvidenceTable";
import { stateName } from "../features/leads/states";
import { plain } from "../features/leads/plain";
import { CallTable } from "../features/voice/CallTable";
import { StartCall } from "../features/voice/StartCall";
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
      {({ run, employer, may_erase, user }, reload) => (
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
          </p>
          <div className="questions">
            <Research employer={employer} run={run} />
            <Qualification employer={employer} />
          </div>
          <Practice employer={employer} run={run} />
          {employer.contacts && (
            <Contacts
              contacts={employer.contacts}
              mayErase={may_erase}
              user={user}
              reload={reload}
            />
          )}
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
          <details>
            <summary>{t("How the place was estimated")}</summary>
            <Checks checks={research.checks} />
            <p>
              {t("Points")}: {number(research.points)}/100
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

function Practice({ employer, run }: { employer: EmployerFacts; run: Run }) {
  const { practice } = employer;
  if (!practice || (!practice.start && practice.calls.length === 0)) return null;
  return (
    <section id="practice">
      {practice.start && (
        <StartCall
          start={{ id: run.campaign, city: run.city, persona: run.persona, url: practice.start }}
          practises={employer}
        />
      )}
      {practice.calls.length > 0 && (
        <CallTable
          calls={practice.calls}
          caption={t("Simulated practice calls. Nobody at this company said this.")}
        />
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
          "Counts only facts that a person has confirmed, a verified buyer and real interest. Score: {score}/100.",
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
                {number(points)}/{number(max)}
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
