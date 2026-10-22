import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { api, Health } from "@/api";
import { AppDock } from "@/components/AppDock";
import { Skeleton } from "@/components/ui/skeleton";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { JobsProvider } from "@/lib/jobs";
import { useRoute } from "@/lib/router";
import { refreshVideoModes, useVideoModes } from "@/lib/videoModes";
import EpisodePage from "@/pages/EpisodePage";
import SeriesPage from "@/pages/SeriesPage";
import SettingsPage from "@/pages/SettingsPage";

// Recharts-heavy pages load on demand to keep the first load small on phones
const AnalyticsPage = lazy(() => import("@/pages/AnalyticsPage"));
const PublishPage = lazy(() => import("@/pages/PublishPage"));

export default function App() {
  const route = useRoute();
  useVideoModes(); // loads the model list once; labels everywhere re-render when it arrives
  const [health, setHealth] = useState<Health | null>(null);
  const refreshHealth = useCallback(
    () => api.health().then(setHealth).catch(() => setHealth({ ollama: false, comfyui: false })), []);
  useEffect(() => {
    refreshHealth();
    const t = window.setInterval(refreshHealth, 15000);
    return () => window.clearInterval(t);
  }, [refreshHealth]);

  const [a, b] = route.params;
  let page;
  switch (route.page) {
    case "episode": page = <EpisodePage projectId={a} />; break;
    case "analytics": page = <AnalyticsPage />; break;
    case "publish": page = <PublishPage seriesId={a === "p" ? undefined : a} projectId={a === "p" ? b : undefined} />; break;
    case "settings": page = <SettingsPage onChanged={() => { refreshHealth(); refreshVideoModes(); }} />; break;
    default: page = <SeriesPage seriesId={a} />;
  }

  return (
    <TooltipProvider delayDuration={300}>
      <JobsProvider>
        <div className="min-h-svh">
          <main className="mx-auto w-full max-w-6xl px-4 pt-4 pb-28 sm:px-6 sm:pt-6">
            <Suspense fallback={<Skeleton className="h-64 w-full" />}>{page}</Suspense>
          </main>
          <AppDock active={route.page === "episode" ? "series" : route.page} health={health} />
        </div>
        <Toaster position="top-center" richColors />
      </JobsProvider>
    </TooltipProvider>
  );
}
