import { Page } from "../components/layout/Page";
import { savedAt } from "../components/savedAt";
import { Synthetic } from "../components/Synthetic";
import type { EmployerAnswer, EmployerFacts, Run } from "../features/leads/api";
import { EvidenceTable } from "../features/leads/EvidenceTable";
import { stateName } from "../features/leads/states";
import { plain } from "../features/leads/plain";
import { runUrl } from "../routes/route";

export function EmployerPage({ run: runId, employer: id }: { run: string; employer: string }) {
  return (
    <Page<EmployerAnswer>
      section="Leads"
      url={`/api/v1/leads/${runId}/${id}/`}
      list="employer"
      title={({ employer }) => employer.name}
    >
      {({ run, employer }) => (
        <>
          <p className="path">
            <a href={runUrl(run.id)}>
              Back to {run.city}, {run.persona}
            </a>
          </p>
          <h1>{employer.name}</h1>
          <p className="intro">
            {[employer.address, employer.industry].filter(Boolean).join(", ")}. As saved on{" "}
            {savedAt(run.saved_at)}.
          </p>
          {run.synthetic && <Synthetic />}
          <p className="actions">
            {employer.links.drafts && employer.drafts !== null && employer.drafts > 0 && (
              <a className="main" href={employer.links.drafts}>
                Open the drafts for {run.persona} ({employer.drafts})
              </a>
            )}
            {employer.drafts === 0 && <span>No drafts for {run.persona}.</span>}
            {employer.links.company && (
              <a href={employer.links.company}>
                Company record
                {employer.contacts !== null && ` (contacts on file: ${employer.contacts})`}
              </a>
            )}
            <a href={employer.links.record}>This result in the CRM tables</a>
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
      <h2>Ready to prepare outreach?</h2>
      <p className="verdict state">{stateName(state, run.ranked)}</p>
      <p>An estimate from public sources. It only decides whom to research first.</p>
      {research && (
        <>
          <h3>Missing facts</h3>
          <Parts text={missing ?? ""} none="None" />
          <h3>Fit for {run.persona}</h3>
          <Parts text={research.fit} none="Not recorded in this run" />
          <h3>Why it is in place {research.rank}</h3>
          <Parts text={research.reasons} none="No reason recorded" />
          <p>
            {research.points} research points
            {research.tied > 1 && `, the same as ${research.tied - 1} others`}. {research.evidence}
          </p>
        </>
      )}
    </section>
  );
}

// What the reasons mean depends on the official rules: backend/engines/lead_engine/scoring.py.
const REASONS: Record<string, string> = {
  eligible: "The place fits",
  review: "Open questions",
  exclude: "Why it is excluded",
};

function Qualification({ employer }: { employer: EmployerFacts }) {
  return (
    <section>
      <h2>A qualified lead?</h2>
      <p className="verdict">{employer.qualified ? "Yes" : "No"}</p>
      <p>
        Counts only facts that a person has confirmed, a verified buyer and real interest. Score:{" "}
        {employer.score} of 100.
      </p>
      {employer.eligibility_reasons.length > 0 && (
        <>
          <h3>{REASONS[employer.eligibility] ?? "Reasons"}</h3>
          <ul>
            {employer.eligibility_reasons.map((reason) => (
              <li key={reason}>{plain(reason)}</li>
            ))}
          </ul>
        </>
      )}
      <h3>Points and reasons</h3>
      <ul>
        {employer.factors.map(({ factor, points, max, reason }) => (
          <li key={factor}>
            <b>
              {plain(factor)}: {points} of {max}
            </b>{" "}
            {plain(reason)}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The backend joins such lists with semicolons. */
function Parts({ text, none }: { text: string; none: string }) {
  const parts = text.split("; ").filter(Boolean);
  if (parts.length === 0) return <p>{none}</p>;
  return (
    <ul>
      {parts.map((part) => (
        <li key={part}>{plain(part)}</li>
      ))}
    </ul>
  );
}
