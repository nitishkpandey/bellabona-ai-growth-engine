// Every page has its own address, so links, "Back" and reloading work as anywhere on the web.
// Django serves the same file for all of them: backend/config/urls.py.

const HOME = "/dashboard/";
const LEADS = `${HOME}leads/`;

export type Route =
  | { page: "overview" }
  | { page: "leads" }
  | { page: "run"; run: string }
  | { page: "employer"; run: string; employer: string };

export function currentRoute(path = window.location.pathname): Route {
  if (!path.startsWith(LEADS)) return { page: "overview" };
  const [run, employer] = path.slice(LEADS.length).split("/");
  if (run && employer) return { page: "employer", run, employer };
  return run ? { page: "run", run } : { page: "leads" };
}

export const overviewUrl = (campaign: number) => `${HOME}?campaign=${campaign}`;
export const leadsUrl = LEADS;
export const runUrl = (run: string) => `${LEADS}${run}/`;
export const employerUrl = (run: string, employer: number) => `${LEADS}${run}/${employer}/`;
