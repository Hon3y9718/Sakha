# AgentOS character: art brief

A self-contained brief for an illustrator or an image or 3D generator. The placeholder in
`src/agentos/web/static/vendor/character/` shows the idea; it is not the final art.

## Who it is
The calm, capable assistant that runs errands for one person: reads the mail, tidies files,
books things, and always comes back to ask before anything risky. A small courier, not a boss
and not a pet. Steady, kind, a little earnest.

Shape: a soft rounded body like a smooth river stone or a pebble of clay, slightly wider at the
bottom, with two short stubby arms, a satchel strap across the body and one small brass pin on
the strap. The silhouette must be recognisable as a black shape at 64 px.

Not allowed: a human face or human proportions, a chrome or metal robot, glowing eyes, a
sparkle, orb, star, brain, lightbulb, circuit pattern or any other AI-mascot cliche, purple or
neon colours, text or letters on the character.

## Look
- Soft "clay" 3D: rounded forms, matte surface, gentle subsurface warmth, no hard specular shine.
- Warm studio lighting from the upper left, one soft contact shadow under the body, no background.
- Body colour: apricot clay (around #eba574, lighter #ffe2c4 in the light, deeper #b8613a in
  shade). Strap: walnut brown (#5a3a28). Pin: aged brass (#d9ac52). Eyes: dark umber (#2a1d16)
  with one small white catch-light.
- It must sit well on all eight themes in light and dark: bone and paper, graphite, sand,
  lamp-black, pure white and pure black, sage, kraft. Check it on #ffffff, #000000, #f5f1ea and
  #12110f before delivery.

## Personality and expression rules
Calm and attentive. Never smug, never sly, never frightened, never crying, never angry. Around
approvals it looks serious and safe: steady eyes, a level mouth, no jokes. Small, quiet joy when
a task is done.

## Poses (one image each)
| Name | When it shows | Pose |
|---|---|---|
| `idle` | empty chat, sign-in, sidebar | standing, eyes forward, small closed smile |
| `thinking` | a task is running | eyes looking up and aside, mouth small, two small clay beads rising beside the head |
| `waiting` | a task waits for the owner's answer (the inline card, never the approval steps) | one arm raised at shoulder height, eyes forward, level mouth |
| `done` | a task finished well | eyes closed in happy arcs, open smile, arms relaxed |
| `refused` | the owner refused or a task was cancelled | standing straight, eyes forward, level mouth, calm, no sadness |
| `lost` | an error, a missing page, the connection lost | slight tilt, round eyes, a small broken dashed arc above the head |

## Deliverables
- For every pose: transparent PNG and WebP at 512, 256 and 64 px square (1:1, the character
  centred with the same baseline in every pose), plus a 2x version of each size.
- An SVG wordmark lockup: the character's head beside the word "AgentOS", no other text.
- File names: `character-<pose>-<size>.webp` and `.png` (for example `character-waiting-256.webp`,
  `character-waiting-256@2x.webp`), and `character-lockup.svg`.
- Budget: each WebP at 256 px under 40 KB; at 64 px under 8 KB.

## Licence and source
The owner must own the art outright or hold a written commercial licence that allows changing,
bundling and redistributing it inside an Apache-2.0 open-source project. Record the creator or
tool, the date, the licence and a link or copy of the licence text. Generated art must come from a
tool whose terms give the owner those rights.

## Consistency tips
- Use the placeholder SVGs as the turnaround reference: same proportions, strap angle, pin place.
- Generate or draw all poses in one session from one reference image; keep camera, light and
  scale fixed; change only arms, eyes, mouth and tilt.
- Review the six together at 64 px on light and dark before accepting any.

## Swapping it in
Replace the files in `src/agentos/web/static/vendor/character/`, update their entries (version,
licence, hashes) in `src/agentos/web/vendored.toml`, and the licence check verifies them. The pages
pick a pose by class name, so no page changes.
