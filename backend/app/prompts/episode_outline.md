Write the outline for episode {number} of the vertical short-drama series "{series_title}".

Series logline: {logline}
Season arc: {series_synopsis}
Genre: {genre}
Visual style: {style}
Target length: {target_seconds} seconds

Recurring characters (fixed cast; use them, keep their names, do not change their looks):
{characters}

Previously on "{series_title}":
{recap}

THIS EPISODE (episode {number}) — {plan_title}
{plan_synopsis}
Planned cliffhanger: {plan_cliffhanger}

{next_episode}

Requirements:
- `title`: the episode title only (no "Episode {number}" prefix).
- Dramatise this episode's plan only, not the whole season. Stay consistent with what happened before. Don't play out the next episode's events; only set them up.
- `hook`: the first 3 seconds.{pickup_note}
- `beats`: 6-10 different beats in order, one sentence each, describing what happens (who does what to whom), not quoted dialogue. Never repeat a beat. Beat 1 is the hook, a middle beat is the twist, the last beat is the cliffhanger.
- The cliffhanger ends the episode on an unanswered shock that sets up the next episode.
- The synopsis covers this episode in 4-6 sentences, ending on the cliffhanger.
- Use the recurring characters above. `new_characters` is usually empty: add at most 2 NEW minor characters only if the plan needs someone not in the cast (e.g. a doctor, a lawyer). New characters use ids {next_ids}, need a full `appearance` (no clothing), `wardrobe` and `voice_style` (how they sound), look distinct from the cast, and must appear in the beats.
