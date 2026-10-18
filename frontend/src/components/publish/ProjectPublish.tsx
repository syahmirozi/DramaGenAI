import { api } from "@/api";
import { ApiUnavailable } from "@/components/analytics/common";
import { useFetch } from "@/components/analytics/useFetch";
import { Skeleton } from "@/components/ui/skeleton";
import { EpisodeEditor, projectTitle } from "./EpisodeEditor";
import { PublishCrumbs } from "./PublishCrumbs";
import { coverOption } from "./SeriesPublish";

/** Full-page publish editor for a standalone drama (or an episode opened directly). */
export function ProjectPublish({ projectId }: { projectId: string }) {
  const data = useFetch(() => api.publishProject(projectId), [projectId]);
  const sid = data.data?.project.series_id;
  const series = useFetch(() => (sid ? api.series(sid) : Promise.resolve(null)), [sid]);

  if (data.error && !data.data) return (
    <div className="space-y-4"><PublishCrumbs current={projectId} /><ApiUnavailable error={data.error} what="Publish" /></div>
  );
  if (!data.data) return <div className="space-y-4"><Skeleton className="h-5 w-48" /><Skeleton className="h-[60svh]" /></div>;

  const p = data.data.project;
  const s = series.data;
  return (
    <div className="space-y-4">
      <PublishCrumbs current={`${p.episode_number ? `EP ${p.episode_number} · ` : ""}${projectTitle(p)}`}
        trail={sid ? [{ label: s?.title || "Series", to: `publish/${sid}` }] : undefined} />
      <h1 className="text-2xl font-bold tracking-tight">{projectTitle(p)}</h1>
      <EpisodeEditor data={data.data} cover={s ? coverOption(s.id, s.cover) : undefined} onChanged={() => void data.reload()} />
    </div>
  );
}
