import { Shell } from "./components/layout/Shell";
import { useOverview } from "./hooks/useOverview";
import { OverviewPage } from "./pages/OverviewPage";

export function App() {
  const { state, reload } = useOverview();
  return (
    <Shell overview={state.overview}>
      <OverviewPage state={state} reload={reload} />
    </Shell>
  );
}
