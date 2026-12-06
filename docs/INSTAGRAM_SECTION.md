# Instagram section (landing page)

Shows the latest Instagram post as a portrait (4:5) card in the **Social** section (navbar link "Social", between **Tiers** and **Developer**), sits opposite the matching X card (mirrored layout, with a small pile of earlier posts each side), and puts the standard Instagram icon in the footer. The layout, the X side, other accounts and the post-rotation steps are in `docs/SOCIAL_SECTION.md`.
Code: `frontend/src/components/InstagramShowcase.jsx` · data: `frontend/src/data/instagram.json` · images: `frontend/public/instagram/`.

## Update the latest post (about two minutes)

1. Save the post picture as **`frontend/public/instagram/latest.jpg`**, portrait **1080 x 1350** (4:5), JPG or WebP, ideally under 300 KB. Any file name works; keep it under `/instagram/`.
2. Edit **`frontend/src/data/instagram.json`**:

```json
{
  "handle": "vayu_gis",
  "profileUrl": "https://www.instagram.com/vayu_gis/",
  "latestPost": {
    "url": "https://www.instagram.com/p/XXXXXXXXXXX/",
    "image": "/instagram/latest.jpg",
    "caption": "Short caption shown under the picture (three lines at most).",
    "date": "2026-12-03"
  }
}
```

3. Commit and push; the site redeploys. `npm run test:ui` checks the file: `url` and `image` must be set together, the URL must be a clean `instagram.com/p|reel|tv/...` link (no tracking parameters such as `?evlk=`), and the image file must exist.

Leave `url` and `image` empty and the card shows a branded **Follow @vayu_gis** state. The same state appears automatically if the image fails to load, so there is never a broken picture.

## Why it is not automatic

Instagram's Basic Display API was shut down on 4 December 2024. Showing the latest post automatically now needs the Instagram API with Instagram Login, which requires a Business or Creator account, a long-lived access token that must be refreshed (it expires), and a small server endpoint to keep the token private and cache the result. That has not been built or tested (Instagram cannot be reached from the development sandbox). If you want it: switch the account to Creator/Business, create a Meta developer app, and the endpoint can feed the same `latestPost` fields, so the component does not change. Third-party feed widgets are the other route; they load external scripts and cannot be styled to this card.

## Behaviour and accessibility

* The card, the **Follow** button and the footer icon open Instagram in a new tab (`noopener noreferrer`). The footer icon is a gold-hairline circle with the standard glyph; the Instagram gradient appears on hover and keyboard focus. It has an accessible name and a visible focus ring.
* Motion (rotating gold ring, morphing liquid blobs, flowing waves, sheen, pointer highlight and tilt) is CSS-only. It stops entirely under `prefers-reduced-motion`, pauses while the section is off screen, and the tilt is ignored on touch.
* Alignment (measured in Chromium at 1440 px and 390 px): the copy's left edge sits on the 1200 px container's left edge and the card's right edge on its right edge (x = 120 and x = 1320 at 1440 px); the card and the copy block share a vertical centre; the footer icon's right edge is the container's right edge and it shares a centre line with the copyright and tagline. On phones the card spans exactly the text column.
