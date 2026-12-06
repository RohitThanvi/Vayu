# Social section (landing page)

The **Social** link in the navbar scrolls to this section, between **Tiers** and **Developer**.

```
 X post | earlier on X | "What's new" (haze) | earlier on Instagram | Instagram post
```

Left and right are mirrored and equal. Each side has the latest post as a framed 4:5 card with a Follow link under it, and up to four earlier posts as a small overlapping pile (newest nearest its card, each older one a little smaller and dimmer; hover lifts one, and shows its date). A pile with fewer than three posts shows faint empty slots, and "More soon" when it has none. On tablets the section folds to two columns (heading on top), on phones to one.

Code: `frontend/src/components/InstagramShowcase.jsx` · data: `frontend/src/data/instagram.json` (Instagram) and `frontend/src/data/social.json` (X and everything else) · images: `frontend/public/instagram/`. Instagram specifics: `docs/INSTAGRAM_SECTION.md`.

## The X side (`social.json`)

```json
{ "platform": "x", "handle": "Vayu_GIS", "url": "https://x.com/Vayu_GIS",
  "latestPost": { "sameAsInstagram": true, "url": "https://x.com/Vayu_GIS/status/<id>" },
  "earlierPosts": [] }
```

* `latestPost.sameAsInstagram: true` copies the image, caption and date from Instagram's latest post, since the two accounts carry the same posts. To use something different on X, set `image` (a local path such as `/instagram/x-only.jpg`, never a remote URL), `caption` and `date` instead.
* `latestPost.url` is the post's `https://x.com/<handle>/status/<id>` link. **Until it is set the card links to the profile**, and the "View on X" label opens @Vayu_GIS. Anything that is not a status link is ignored.
* `earlierPosts` is a list of `{ "url": "<status link>", "image": "/instagram/<file>.jpg", "caption": "...", "date": "YYYY-MM-DD" }`, newest first. Entries with a bad URL or a non-local image are dropped, and the test suite fails if that happens silently. The first caption line is the card's accessible title; hashtag lines are ignored. At most four are shown.
* With no X entry at all the section shows Instagram only.

## When you post (the same post on both)

1. Move the current `latestPost` of `instagram.json` to the top of its `earlierPosts` (keep its image file; give the new post a new file name such as `/instagram/2026-12-20-topic.jpg`).
2. Put the new post in `latestPost` of `instagram.json`.
3. For X: put the previous X post at the top of the X `earlierPosts` (with its status URL and image), and set the X `latestPost.url` to the new post's status link (`sameAsInstagram` keeps the image and caption in step).

Images should be 4:5 portrait. The card slowly zooms the image up to 1.15x and overlays an `@handle` pill at the top and the caption at the bottom, so keep logos and text away from the outer ~10% and the top ~13% of the picture.

## Other accounts (LinkedIn, GitHub, YouTube, ...)

Append `{ "platform": "linkedin", "handle": "...", "url": "https://..." }` to `accounts` in `social.json`. It appears under **Also find us on** below the section and as a footer icon. Only X has its own drawn icon; other platforms get a neutral link icon and their name. `url` must be `https://`; duplicates and `instagram` entries are ignored.

## The haze behind "What's new"

Two layers of fractal noise (an SVG `feTurbulence` filter, tinted gold and steel blue), softly faded at the edges and drifting very slowly. It is decorative (`aria-hidden`), pauses while the section is off screen, and stops entirely under `prefers-reduced-motion`. To change the wording, edit the `CloudHeading` function (heading "What's new" and the line under it).

## Navbar highlight

The active link is chosen by scroll position: the last section whose top has passed a line 30% down the page (the last section when scrolled to the bottom). The previous "last section to reach 40% visible" rule highlighted the wrong link when two short sections were on screen together.
