// Every page has its own address, so links, "Back" and reloading work as anywhere on the web.
// Django serves the same file for all of them: backend/config/urls.py.

const HOME = "/dashboard/";
const CAMPAIGN = `${HOME}campaign/`;
const LEADS = `${HOME}leads/`;
const OUTREACH = `${HOME}outreach/`;
const CREATIVES = `${HOME}creatives/`;
const INBOUND = `${HOME}inbound/`;
const VOICE = `${HOME}voice/`;

export type Route =
  | { page: "overview" }
  | { page: "campaign"; campaign: string }
  | { page: "leads" }
  | { page: "run"; run: string }
  | { page: "employer"; run: string; employer: string }
  | { page: "outreach" }
  | { page: "draft"; draft: string }
  | { page: "voice" }
  | { page: "inbound" }
  | { page: "creatives" }
  | { page: "creative"; creative: string };

export function currentRoute(path = window.location.pathname): Route {
  if (path.startsWith(CAMPAIGN)) {
    return { page: "campaign", campaign: path.slice(CAMPAIGN.length).split("/")[0] ?? "" };
  }
  if (path.startsWith(VOICE)) return { page: "voice" };
  if (path.startsWith(INBOUND)) return { page: "inbound" };
  if (path.startsWith(CREATIVES)) {
    const [creative] = path.slice(CREATIVES.length).split("/");
    return creative ? { page: "creative", creative } : { page: "creatives" };
  }
  if (path.startsWith(OUTREACH)) {
    const [draft] = path.slice(OUTREACH.length).split("/");
    return draft ? { page: "draft", draft } : { page: "outreach" };
  }
  if (!path.startsWith(LEADS)) return { page: "overview" };
  const [run, employer] = path.slice(LEADS.length).split("/");
  if (run && employer) return { page: "employer", run, employer };
  return run ? { page: "run", run } : { page: "leads" };
}

export const overviewUrl = (campaign: number) => `${HOME}?campaign=${campaign}`;
export const leadsUrl = LEADS;
export const runUrl = (run: string) => `${LEADS}${run}/`;
export const employerUrl = (run: string, employer: number) => `${LEADS}${run}/${employer}/`;
export const outreachUrl = OUTREACH;
export const runDraftsUrl = (run: string) => `${OUTREACH}?run=${run}`;
export const draftUrl = (draft: number) => `${OUTREACH}${draft}/`;
export const sequenceUrl = (employer: number, persona: string) =>
  `${OUTREACH}?${new URLSearchParams({ employer: String(employer), persona })}`;
export const creativesUrl = CREATIVES;
export const adUrl = (creative: number) => `${CREATIVES}${creative}/`;
