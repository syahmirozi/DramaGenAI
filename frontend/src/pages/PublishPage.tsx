import { ProjectPublish } from "@/components/publish/ProjectPublish";
import { PublishIndex } from "@/components/publish/PublishIndex";
import { SeriesPublish } from "@/components/publish/SeriesPublish";

/** #/publish (pick), #/publish/<sid> (series), #/publish/p/<pid> (standalone drama or single episode). */
export default function PublishPage({ seriesId, projectId }: { seriesId?: string; projectId?: string }) {
  if (projectId) return <ProjectPublish key={projectId} projectId={projectId} />;
  if (seriesId) return <SeriesPublish key={seriesId} seriesId={seriesId} />;
  return <PublishIndex />;
}
