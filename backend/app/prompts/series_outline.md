Write the series bible for a vertical short-drama series.

Premise: {premise}
Genre: {genre}
Visual style: {style}
Season length: {episode_count} episodes, each about {episode_seconds} seconds

Requirements:
- `title`: a short, punchy series title (2-5 words).
- `logline`: one sentence with the heroine or hero, the central conflict and the stakes.
- `synopsis`: the whole season arc in 5-8 sentences: the inciting incident, how the conflict escalates, the midpoint twist, the darkest moment and how the season ends (on a final cliffhanger that could open a second season).
- 2 to 6 characters, ids c1, c2, c3 ... in order of importance (c1 = lead). Every person the premise mentions must be a character. These are the recurring cast; they keep the same look in every episode.
- `appearance` is a visual prompt for an image model: ethnicity, age look, face, hair colour and style, body type, distinctive features. No clothing there.
- `voice_style` describes how the character sounds for a voice actor: pitch, pace, texture, accent (e.g. "bright, quick, slightly husky young voice"). Make every character's voice clearly different.
- `wardrobe` is the default outfit in visual terms (colours, garments).
- Make the characters visually distinct from each other (hair, colouring, outfit colours).
- `storyline`: exactly {count} entries, numbered {first} to {last}, in order.{chunk_note}
  - Each `synopsis` is 3-4 sentences, names the characters involved (by name), and fits one {episode_seconds}-second episode: one confrontation, one reveal, one turn. Not a whole season in one episode.
  - Each `cliffhanger` is the final image or line of that episode: a shock, a reveal or a threat that the next episode must answer. The next episode opens by picking it up.
  - Escalate across the season: every episode raises the stakes, reveals a secret or flips a relationship. No filler episodes, no repeated beats.
  - Episode 1 sets up the premise itself (who the lead is, the central conflict) and starts with a hook in the first seconds (humiliation, betrayal, a slap, a secret exposed).
  - Don't resolve the central conflict before the last episode.
