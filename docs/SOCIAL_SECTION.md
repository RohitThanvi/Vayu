# Social section (landing page)

The **Social** link in the navbar scrolls to this section, between **Tiers** and **Developer**.

```
 Twitter                                   Instagram
 X post | previous on X | "What's new" | previous on Instagram | Instagram post
```

The two halves are mirrored and equal, each titled **Twitter** / **Instagram** (with its handle) and given its own look: **X** is squared, cool steel-blue, with corner brackets, a dot grid and a scan line, and its gold ring turns the other way; **Instagram** is rounder and warm (amber to violet) with soft bokeh and a slow sheen. Each half has the latest post as a framed 4:5 card with a Follow link under it, and a small cascaded pile of previous posts.

Code: `frontend/src/components/InstagramShowcase.jsx` · data: `frontend/src/data/instagram.json` (Instagram) and `frontend/src/data/social.json` (X and everything else) · images: `frontend/public/instagram/`. Instagram specifics: `docs/INSTAGRAM_SECTION.md`. On tablets the section folds to two columns (heading on top), on phones to one.

## The piles

* **Only the newest two previous posts are real, linked cards** (`PILE_MAX = 2` at the top of the component; change it to show more). A third, faint dashed card behind them is decoration only: it is not a link and is hidden from assistive tech.
* A post with an **image** shows it as the thumbnail. A post **without** one (or whose image fails to load) shows a branded tile (Vayu mark, platform glyph, "Reel" or "Post") that still links to the post. Add an `image` to a post and the tile becomes a thumbnail.
* `instagram.json` and `social.json` may list **more** previous posts than are shown; the extras are kept (newest first) and simply not displayed.
* Hovering a card lifts it and shows its date, if it has one.

## The X side (`social.json`)

```json
{ "platform": "x", "handle": "Vayu_GIS", "url": "https://x.com/Vayu_GIS",
  "latestPost": { "sameAsInstagram": true, "url": "https://x.com/Vayu_GIS/status/<id>" },
  "earlierPosts": [ { "url": "https://x.com/Vayu_GIS/status/<id>" } ] }
```

* `latestPost.sameAsInstagram: true` copies the image, caption and date from Instagram's latest post (the two accounts carry the same posts). To use something different on X, set `image` (a local path such as `/instagram/x-only.jpg`, never a remote URL), `caption` and `date`.
* `latestPost.url` is the post's `https://x.com/<handle>/status/<id>` link (no `?a=…&s=20` tracking part). **Until it is set the card links to the profile**; anything that is not a status link is ignored.
* `earlierPosts`: `url` (status link) is required, `image`, `caption`, `date` optional. Newest first. Entries with a bad URL or a non-local image are dropped, and the test suite fails if that happens silently.
* With no X entry at all the section shows Instagram only.

## When you post (the same post on both)

1. Move the current `latestPost` of `instagram.json` to the top of its `earlierPosts` (keep its image file; give the new post a new file name such as `/instagram/2026-12-20-topic.jpg`) and put the new post in `latestPost`. Use the clean link (`https://www.instagram.com/reel/<code>/`, no `?utm_source=…`).
2. For X: put the previous X post at the top of the X `earlierPosts`, and set the X `latestPost.url` to the new post's status link (`sameAsInstagram` keeps the image and caption in step).

Images should be 4:5 portrait. The card slowly zooms the image up to 1.15x and overlays an `@handle` pill at the top and the caption at the bottom, so keep logos and text away from the outer ~10% and the top ~13% of the picture.

## Other accounts (LinkedIn, GitHub, YouTube, ...)

Append `{ "platform": "linkedin", "handle": "...", "url": "https://..." }` to `accounts` in `social.json`. It appears under **Also find us on** below the section and as a footer icon. Only X has its own drawn icon; other platforms get a neutral link icon and their name. `url` must be `https://`; duplicates and `instagram` entries are ignored.

## The haze behind "What's new"

Five layers of fractal noise (an SVG `feTurbulence` filter): two golds that cross-fade in opposite phase so the shapes keep changing, a steel-blue one leaning towards the X side, an amber one towards the Instagram side, and pale wisps. Each drifts, turns and breathes at its own pace (20 to 40 seconds a cycle), each fades to nothing at its own edge, and the whole haze leans a little towards the mouse pointer. Each filter is rendered once and then only moved and faded by the compositor, so it is cheap. It is decorative (`aria-hidden`), pauses while the section is off screen, and stops entirely (and ignores the pointer) under `prefers-reduced-motion`. To change the wording, edit `CloudHeading`.

## Navbar highlight

The active link is chosen by scroll position: the last section whose top has passed a line 30% down the page (the last section when scrolled to the bottom). The previous "last section to reach 40% visible" rule highlighted the wrong link when two short sections were on screen together.
