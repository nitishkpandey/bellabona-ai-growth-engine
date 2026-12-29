import { EmployerPage } from "./pages/EmployerPage";
import { LeadsPage } from "./pages/LeadsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { RunPage } from "./pages/RunPage";
import { currentRoute } from "./routes/route";

export function App() {
  const route = currentRoute();
  switch (route.page) {
    case "overview":
      return <OverviewPage />;
    case "leads":
      return <LeadsPage />;
    case "run":
      return <RunPage run={route.run} />;
    case "employer":
      return <EmployerPage run={route.run} employer={route.employer} />;
  }
}
