# Social section (landing page)

The **Social** link in the navbar scrolls to this section, between **Tiers** and **Developer**. It shows the latest Instagram post as a card, a short list of earlier posts, and, once you add them, chips for other accounts (X, LinkedIn, ...). The footer carries one icon per account.

Code: `frontend/src/components/InstagramShowcase.jsx` · data: `frontend/src/data/instagram.json` (Instagram) and `frontend/src/data/social.json` (everything else) · images: `frontend/public/instagram/`. Instagram details: `docs/INSTAGRAM_SECTION.md`.

## Add another account (X / Twitter, LinkedIn, GitHub, YouTube, ...)

Append one entry to `accounts` in `frontend/src/data/social.json`, commit and push:

```json
{ "accounts": [
  { "platform": "x", "handle": "yourhandle", "url": "https://x.com/yourhandle" }
] }
```

* `platform`: `x` (`twitter` also works), `linkedin`, `github`, `youtube`, `facebook`, `threads`, `telegram`, or any other name. Only X has its own drawn icon; every other platform gets a neutral link icon and its name, so nothing breaks.
* `handle` is optional (shown as `@handle`). `url` must start with `https://`; anything else is ignored. Duplicate URLs and `instagram` entries are ignored (Instagram is configured in `instagram.json`).
* The entry appears under **Also find us on** in the section and as a circle icon after the Instagram one in the footer. With no entries the section looks exactly like the Instagram-only version.
* The test suite (`npm run test:ui`) fails if an entry in `social.json` is invalid, so a typo cannot ship silently.

## When you post on Instagram

1. Move the current `latestPost` object into the top of `earlierPosts` in `instagram.json` (keep its image file; give the new post a new file name such as `/instagram/2026-12-20-topic.jpg` so older images are not overwritten).
2. Put the new post in `latestPost`.
3. The list shows the first three valid `earlierPosts` entries, so put the newest first. Each needs a clean `https://www.instagram.com/p|reel|tv/<code>/` URL (no tracking parameters), an `image` under `/instagram/`, and optionally a `caption` (first line is the title, the next line is the preview; hashtag lines are not shown) and a `date`.

Images should be 4:5 portrait. The card slowly zooms the featured image up to 1.15x and overlays an `@handle` pill at the top and the caption at the bottom, so keep logos and text away from the outer ~10% and the top ~13% of the picture.

## Navbar highlight

The active link is chosen by scroll position: the last section whose top has passed a line 30% down the page (the last section when scrolled to the bottom). The previous "last section to reach 40% visible" rule highlighted the wrong link when two short sections were on screen together.
