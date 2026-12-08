# Tamkar page — text tags (v4)

Source text: `/workspace/tamkar-web-content/chapter1_en.md`. Build: `python3 build.py` (option `--md PATH` for a test copy) → `index.html`.
Do not hand-edit `index.html`.

## Lines
- **Dialogue:** `[Speaker:expression] text` — shown in the dialogue box with the name tag and portraits.
- **Narration:** `(Narration|portrait)` — author text, no speaker. Shown as **centered white text over a lightly blurred,
  darkened scene**, outside any box (no frame, no italic). Portraits, the dialogue box and offer/trade cards are hidden.
  `portrait` (`keep` / `none` / `speaker:expression`) still drives the portrait state for the next dialogue line.
  Typewriter + tap-to-complete apply.
- **Time caption:** `{TIME A few minutes later…}` on its own line — its **own step**, same centered-overlay style,
  smaller and letter-spaced, upper-case. Replaces the old `## Scene …` title cards (headings are ignored).
- **Source link:** `{SRC Label | https://url}` on its own line directly after a narration line — small muted underlined
  link under the centered text, opens in a new tab. Tapping it does **not** advance the story. Several in a row = several links.

## Inventory tags `{...}`
`{INV}`, `{OFFER}`, `{TRADE}`, `{GAIN}`, `{LOSE}`, `{PRICE}` — unchanged from v2. Any `{...}` inventory/offer/trade tag on its own line attaches to the **preceding step regardless of order**, so `{SRC}`
between a narration line and its `{TRADE}` does not split them. Exception: tags that follow a removed `## Scene …`
heading (with no step in between) go to the **next** step. In the current text each scene-start `{INV}` sits right after a
`{TIME}` caption, so it fires on that TIME step.

## Start of the page
No cover / intro screen: the story starts on the first line. A small pulsing ▼ at the bottom is shown once and
disappears after the first advance.
