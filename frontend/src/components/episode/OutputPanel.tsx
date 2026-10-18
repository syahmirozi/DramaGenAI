import { useState } from "react";
import { Download, Film, LoaderCircle, Music, Rocket, Upload, X } from "lucide-react";
import { api, fileUrl, Project, projectDir } from "@/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FilePickButton, toastError } from "@/components/series/shared";

export function OutputPanel({ project, setProject, busy, publishHref }:
  { project: Project; setProject: (p: Project) => void; busy: boolean; publishHref: string }) {
  const [uploading, setUploading] = useState(false);
  const url = fileUrl(project.id, project.output);
  const upload = async (f: File) => {
    setUploading(true);
    try { setProject(await api.uploadMusic(project.id, f)); } catch (e) { toastError(e); } finally { setUploading(false); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,380px)_1fr]">
      <Card className="gap-3 p-4">
        {url ? (
          <>
            <video src={url} controls playsInline className="mx-auto max-h-[70svh] w-full rounded-lg bg-black" />
            <Button asChild><a href={url} download={`${project.story?.title ?? project.id}.mp4`}><Download /> Download MP4</a></Button>
            <p className="text-xs break-all text-muted-foreground">Saved in projects/{projectDir(project.id)}/{project.output}</p>
          </>
        ) : (
          <div className="flex flex-col items-center gap-2 py-10 text-center text-sm text-muted-foreground">
            <Film className="size-8" /> Not assembled yet. Run "Assemble" once keyframes are done.
          </div>
        )}
      </Card>
      <div className="space-y-4">
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="flex items-center gap-2 text-base"><Music className="size-4" /> Background music</CardTitle>
            <CardDescription>Optional. Mixed quietly under the dialogue and looped to fit. Re-assemble to apply.</CardDescription>
          </CardHeader>
          <CardContent className="px-4">
            {project.music ? (
              <div className="flex flex-wrap items-center gap-2">
                <audio src={fileUrl(project.id, project.music)} controls className="h-9 min-w-0 flex-1" />
                <Button variant="ghost" size="sm" disabled={busy}
                  onClick={() => api.removeMusic(project.id).then(setProject).catch(toastError)}><X /> Remove</Button>
              </div>
            ) : (
              <FilePickButton variant="outline" accept="audio/*" disabled={busy || uploading} onFile={upload}>
                {uploading ? <LoaderCircle className="animate-spin" /> : <Upload />} Upload music
              </FilePickButton>
            )}
          </CardContent>
        </Card>
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="flex items-center gap-2 text-base"><Rocket className="size-4" /> Publish</CardTitle>
            <CardDescription>Trim, add title cards, write the caption and export the version to post.</CardDescription>
          </CardHeader>
          <CardContent className="px-4">
            <Button asChild variant="secondary"><a href={publishHref}>Open Publish</a></Button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
