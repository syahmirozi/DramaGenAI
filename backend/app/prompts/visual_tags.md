Turn these descriptions into short tag lists for an image model ({style_note}).
The tags are reused in every shot so each person and place looks the same everywhere.

Rules:
- {tag_rule}
- `body_tags`: age look, gender, skin, hair colour + length + style, eye colour, build, one or two distinctive features. No clothing. 6-12 tags.
- `outfit_tags`: the garments with their colours. 3-8 tags. No body features.
- Keep exact colours from the description; make each character's tags clearly different from the others.
- An age under 4 is a baby/toddler, 4-12 a child, 13-17 a teenager: say so in `body_tags`.
- `tags` for a location: the kind of place, era/style, key furniture or landmarks, materials, dominant colours. 6-12 tags. No people.
- Return one entry for every id below, same ids.

Characters (id | age | gender | appearance | outfit):
{characters}

Locations (id | name | description):
{locations}
