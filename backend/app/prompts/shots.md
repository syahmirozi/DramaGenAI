Break this episode into scenes and shots.

Title: {title}
Synopsis: {synopsis}
Hook: {hook}
Twist: {twist}
Cliffhanger: {cliffhanger}
Visual style: {style}

Beats (cover every beat, in this order):
{beats}

Characters (use these ids only):
{characters}

Requirements:
- Follow the beats in order; each beat gets 1-3 shots.
- About {shot_count} shots in total across 2-4 scenes ({target_seconds} seconds, each shot 2-6 seconds).
- Shot 1 is the hook. The last shot is the cliffhanger.
- `visual` describes one still frame: who is in it (by name), pose, facial expression, setting, lighting. Do not describe clothing (it is fixed per character).
- `motion` describes movement over the shot in one sentence: subject action plus camera move (e.g. "she throws the cup at him, handheld camera shakes", "he turns away slowly, slow push-in on his face"). A video model animates this, so it must contain visible movement.
- Use 2-4 scenes; a new scene is a new location or a jump in time.
- A shot shows one moment. Don't put several actions ("enters, looks, and leaves") into one shot.
- `characters` lists ids of everyone visible. Use [] for empty shots (establishing, inserts).
- `dialogue`: 0-2 lines per shot, each 3-15 words, from characters in that shot or 'narrator'. Most shots should have dialogue.
- Vary shot types; use close-ups for emotional beats.
