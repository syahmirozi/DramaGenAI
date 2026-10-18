import { Shot, Stage, Story } from "@/api";

export type RunOpts = { shot_ids?: string[]; char_ids?: string[] };
export type RunFn = (stage: Stage, opts?: RunOpts) => void;
export type EditFn = (fn: (s: Story) => void) => void;

export const allShots = (s: Story) => s.scenes.flatMap((sc) => sc.shots);
export const findShot = (s: Story, id: string): Shot | undefined => allShots(s).find((x) => x.id === id);

/**
 * The UI only edits text. Media written by jobs while a draft was open must survive a save,
 * so copy media fields from the server story (audio only while the line text is unchanged).
 */
export function mergeMedia(draft: Story, server?: Story | null): Story {
  if (!server) return draft;
  const out: Story = structuredClone(draft);
  const shots = new Map(allShots(server).map((s) => [s.id, s]));
  for (const sh of allShots(out)) {
    const s = shots.get(sh.id);
    if (!s) continue;
    Object.assign(sh, {
      keyframe: s.keyframe, keyframe_seed: s.keyframe_seed, qc_score: s.qc_score, qc_notes: s.qc_notes,
      clip: s.clip, clip_seed: s.clip_seed, clip_model: s.clip_model,
    });
    sh.dialogue.forEach((ln, i) => {
      const sl = s.dialogue[i];
      if (sl && sl.text === ln.text && sl.character_id === ln.character_id) { ln.audio = sl.audio; ln.audio_s = sl.audio_s; }
    });
  }
  const chars = new Map(server.characters.map((c) => [c.id, c]));
  for (const c of out.characters) {
    const s = chars.get(c.id);
    if (s) { c.portrait = s.portrait; c.portrait_seed = s.portrait_seed; }
  }
  return out;
}
