import { CampaignPage } from "./pages/CampaignPage";
import { CreativePage } from "./pages/CreativePage";
import { CreativesPage } from "./pages/CreativesPage";
import { DraftPage } from "./pages/DraftPage";
import { EmployerPage } from "./pages/EmployerPage";
import { InboundPage } from "./pages/InboundPage";
import { LeadsPage } from "./pages/LeadsPage";
import { OutreachPage } from "./pages/OutreachPage";
import { OverviewPage } from "./pages/OverviewPage";
import { RunPage } from "./pages/RunPage";
import { VoicePage } from "./pages/VoicePage";
import { currentRoute } from "./routes/route";

export function App() {
  const route = currentRoute();
  switch (route.page) {
    case "overview":
      return <OverviewPage />;
    case "campaign":
      return <CampaignPage campaign={route.campaign} />;
    case "leads":
      return <LeadsPage />;
    case "run":
      return <RunPage run={route.run} />;
    case "employer":
      return <EmployerPage run={route.run} employer={route.employer} />;
    case "outreach":
      return <OutreachPage />;
    case "draft":
      return <DraftPage draft={route.draft} />;
    case "voice":
      return <VoicePage />;
    case "inbound":
      return <InboundPage />;
    case "creatives":
      return <CreativesPage />;
    case "creative":
      return <CreativePage creative={route.creative} />;
  }
}
