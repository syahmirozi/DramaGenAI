import { SeriesDetailView } from "@/components/series/SeriesDetailView";
import { SeriesList } from "@/components/series/SeriesList";

/** #/series (list) and #/series/<sid> (detail). */
export default function SeriesPage({ seriesId }: { seriesId?: string }) {
  return seriesId ? <SeriesDetailView key={seriesId} sid={seriesId} /> : <SeriesList />;
}
