/**
 * InstagramShowcase.jsx — the landing page's Instagram section (portrait 4:5 card) and the footer Instagram icon.
 *
 * WHY THE DATA IS A SMALL JSON FILE, NOT A LIVE FEED: Instagram's Basic Display API was shut down on 4 Dec 2024. Pulling "the latest post" automatically now needs a
 * Business/Creator account, a long-lived access token that must be refreshed, and a server to hold it. Until that is set up, the latest post is described in
 * src/data/instagram.json (post URL, image path under /public, caption, date); pushing a change redeploys the site. With no post configured, or if the image fails
 * to load, the card shows a branded "Follow" state instead of a broken image. See docs/INSTAGRAM_SECTION.md.
 *
 * Motion is CSS-only and decorative: a rotating gold ring, morphing liquid blobs behind the card, two flowing waves under the caption, a slow sheen and a
 * pointer-following highlight. All of it stops under prefers-reduced-motion, and the infinite animations pause while the section is off screen.
 */
import { useEffect, useId, useRef, useState } from 'react';
import igData from '../data/instagram.json';
import socialData from '../data/social.json';

// Same palette as LandingPage's S object (not imported: LandingPage imports this file).
const GOLD = '#c9a86a';
const GOLD_BRIGHT = '#f5d98a';
const ACCENT = '#7eb8d4';
const NAVY = '#0a0e18';
const MONO = "'JetBrains Mono','Courier New',monospace";

// Seamless wave: four 600-unit periods; the SVG is 200% wide and slides by -50% (two periods), so the loop has no seam.
const WAVE = (() => {
  let d = 'M0 60';
  for (let k = 0; k < 4; k++) d += ` C${k * 600 + 150} 0 ${k * 600 + 450} 120 ${k * 600 + 600} 60`;
  return `${d} V120 H0 Z`;
})();

/** The standard Instagram glyph (rounded square, lens, flash dot). `brand` paints it with the Instagram gradient. */
export function InstagramGlyph({ size = 20, color = 'currentColor', brand = false }) {
  const id = `ig${useId().replace(/[^a-zA-Z0-9]/g, '')}`;
  const paint = brand ? `url(#${id})` : color;
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style={{ display: 'block' }}>
      {brand && (
        <defs>
          <linearGradient id={id} x1="2" y1="22" x2="22" y2="2" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#feda75" /><stop offset="0.25" stopColor="#fa7e1e" /><stop offset="0.5" stopColor="#d62976" />
            <stop offset="0.75" stopColor="#962fbf" /><stop offset="1" stopColor="#4f5bd5" />
          </linearGradient>
        </defs>
      )}
      <rect x="3" y="3" width="18" height="18" rx="5.2" stroke={paint} strokeWidth="1.8" />
      <circle cx="12" cy="12" r="4.1" stroke={paint} strokeWidth="1.8" />
      <circle cx="17.35" cy="6.65" r="1.1" fill={paint} />
    </svg>
  );
}

// ---- Other platforms (plug and play) ---------------------------------------------------------------------------------------------------------------
// Add an entry to src/data/social.json -> accounts ({ platform, handle, url }) and it shows up in the Social section and as a footer icon. Only the X
// glyph is drawn; any other platform gets a neutral link glyph with its name, so nothing breaks for a platform that has no icon here yet.
const X_PATH = 'M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z';
const PLATFORM_ALIASES = { twitter: 'x' };
const PLATFORM_LABELS = { x: 'X', linkedin: 'LinkedIn', github: 'GitHub', youtube: 'YouTube', facebook: 'Facebook', threads: 'Threads', telegram: 'Telegram' };

/** Valid, de-duplicated non-Instagram accounts from social.json. https links only; Instagram is configured in instagram.json, so it is skipped here. */
export function socialAccounts(data = socialData) {
  const seen = new Set();
  return (Array.isArray(data && data.accounts) ? data.accounts : []).flatMap((a) => {
    const raw = String((a && a.platform) || '').trim().toLowerCase();
    const platform = PLATFORM_ALIASES[raw] || raw;
    const url = String((a && a.url) || '').trim();
    if (!platform || platform === 'instagram' || !/^https:\/\/[^\s]+$/.test(url) || seen.has(url)) return [];
    seen.add(url);
    const label = PLATFORM_LABELS[platform] || platform.charAt(0).toUpperCase() + platform.slice(1);
    const handle = String((a && a.handle) || '').replace(/^@/, '').trim();
    return [{ platform, label, handle, url, name: handle ? `${label} @${handle}` : label,
      latestPost: a.latestPost && typeof a.latestPost === 'object' ? a.latestPost : null, earlierPosts: Array.isArray(a.earlierPosts) ? a.earlierPosts : [] }];
  });
}

export function SocialGlyph({ platform, size = 18, color = 'currentColor' }) {
  if (platform === 'x') return <svg width={size} height={size} viewBox="0 0 24 24" fill={color} aria-hidden="true" focusable="false" style={{ display: 'block' }}><path d={X_PATH} /></svg>;
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" style={{ display: 'block' }}>
      <path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" />
    </svg>
  );
}

const PILE_MAX = 4;
const POST_URL_RE = /^https:\/\/www\.instagram\.com\/(p|reel|tv)\/[A-Za-z0-9_-]+\/?$/;
/** Up to four earlier posts (newest first as listed in the file), skipping malformed entries and the featured post itself. */
export function earlierPosts(data = igData, limit = PILE_MAX) {
  const latest = data && data.latestPost && data.latestPost.url;
  return (Array.isArray(data && data.earlierPosts) ? data.earlierPosts : [])
    .filter((p) => p && POST_URL_RE.test(String(p.url || '')) && String(p.image || '').startsWith('/instagram/') && p.url !== latest)
    .slice(0, limit);
}

/** Footer icons: Instagram (as before) followed by one quiet circle per extra account from social.json. */
export function SocialFooterLinks({ data = igData, social = socialData, size = 17 }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
      <InstagramFooterLink data={data} size={size} />
      {socialAccounts(social).map((a) => (
        <a key={a.url} className="vayu-igf" href={a.url} target="_blank" rel="noopener noreferrer" aria-label={`Vayu on ${a.name}, opens in a new tab`} title={a.name}>
          <span><SocialGlyph platform={a.platform} size={size} /></span>
        </a>
      ))}
    </span>
  );
}

/** Footer icon: a quiet gold-hairline circle with the standard glyph; the Instagram gradient appears on hover and keyboard focus. */
export function InstagramFooterLink({ data = igData, size = 17 }) {
  return (
    <>
      <style>{`
        .vayu-igf { position: relative; display: inline-grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; flex: none;
          color: rgba(255,255,255,0.68); border: 1px solid rgba(201,168,106,0.38); background: rgba(22,31,51,0.55); text-decoration: none;
          transition: border-color .25s ease, box-shadow .25s ease, transform .25s ease, color .25s ease; }
        .vayu-igf > span { grid-area: 1 / 1; display: grid; place-items: center; transition: opacity .25s ease, transform .25s ease; }
        .vayu-igf .vayu-igf-brand { opacity: 0; transform: scale(.85); }
        .vayu-igf:hover, .vayu-igf:focus-visible { border-color: ${GOLD}; box-shadow: 0 0 0 4px rgba(201,168,106,0.10), 0 6px 22px rgba(201,168,106,0.28); transform: translateY(-2px); }
        .vayu-igf:hover .vayu-igf-plain, .vayu-igf:focus-visible .vayu-igf-plain { opacity: 0; transform: scale(1.1); }
        .vayu-igf:hover .vayu-igf-brand, .vayu-igf:focus-visible .vayu-igf-brand { opacity: 1; transform: scale(1); }
        .vayu-igf:focus-visible { outline: 2px solid ${GOLD_BRIGHT}; outline-offset: 3px; }
        @media (prefers-reduced-motion: reduce) { .vayu-igf, .vayu-igf > span { transition: none; } .vayu-igf:hover, .vayu-igf:focus-visible { transform: none; } }
      `}</style>
      <a className="vayu-igf" href={data.profileUrl} target="_blank" rel="noopener noreferrer" aria-label={`Vayu on Instagram (@${data.handle}), opens in a new tab`} title={`@${data.handle} on Instagram`}>
        <span className="vayu-igf-plain"><InstagramGlyph size={size} /></span>
        <span className="vayu-igf-brand"><InstagramGlyph size={size} brand /></span>
      </a>
    </>
  );
}

function Corner({ pos }) {
  // A small gold bracket; rotated into each of the four corners.
  const rot = { tl: 0, tr: 90, br: 180, bl: 270 }[pos];
  const at = { tl: { top: 13, left: 13 }, tr: { top: 13, right: 13 }, br: { bottom: 13, right: 13 }, bl: { bottom: 13, left: 13 } }[pos];
  return (
    <svg className="vayu-ig-corner" width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true" style={{ position: 'absolute', ...at, transform: `rotate(${rot}deg)` }}>
      <path d="M1 19V7a6 6 0 0 1 6-6h12" stroke={GOLD_BRIGHT} strokeWidth="1.3" strokeLinecap="round" />
      <circle cx="1" cy="19" r="1.2" fill={GOLD_BRIGHT} />
    </svg>
  );
}

const CSS = `
  .vayu-ig-foil { background: linear-gradient(100deg, ${GOLD} 0%, ${GOLD_BRIGHT} 38%, #fff4d6 50%, ${GOLD_BRIGHT} 62%, ${GOLD} 100%); background-size: 220% 100%;
    -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; color: ${GOLD_BRIGHT}; animation: vayu-ig-foil 8s ease-in-out infinite; }

  .vayu-ig-stage { position: relative; width: 100%; aspect-ratio: 4 / 5; }
  .vayu-ig-blobs { position: absolute; inset: -12%; pointer-events: none; -webkit-mask-image: radial-gradient(closest-side, #000 62%, transparent 100%); mask-image: radial-gradient(closest-side, #000 62%, transparent 100%); }
  .vayu-ig-blob { position: absolute; filter: blur(30px); mix-blend-mode: screen; will-change: transform, border-radius;
    border-radius: 42% 58% 63% 37% / 40% 45% 55% 60%; animation: vayu-ig-morph 15s ease-in-out infinite, vayu-ig-drift 24s ease-in-out infinite; }
  .vayu-ig-blob:nth-child(1) { width: 62%; height: 52%; left: 2%;  top: 4%;  background: ${GOLD};        opacity: .50; }
  .vayu-ig-blob:nth-child(2) { width: 54%; height: 46%; right: 0;  top: 30%; background: ${ACCENT};      opacity: .34; animation-delay: -5s, -9s; }
  .vayu-ig-blob:nth-child(3) { width: 48%; height: 42%; left: 18%; bottom: 0; background: ${GOLD_BRIGHT}; opacity: .30; animation-delay: -9s, -3s; }
  .vayu-ig-blob:nth-child(4) { width: 36%; height: 32%; left: 0;    bottom: 18%; background: #5b6bb5;     opacity: .30; animation-delay: -3s, -14s; }

  .vayu-ig-frame { position: absolute; inset: 0; display: block; border-radius: 24px; overflow: hidden; text-decoration: none; color: inherit; cursor: pointer;
    transform: perspective(900px) rotateX(var(--ig-rx, 0deg)) rotateY(var(--ig-ry, 0deg)); transition: transform .35s cubic-bezier(.16,1,.3,1), box-shadow .35s ease;
    box-shadow: 0 34px 70px rgba(0,0,0,.55), 0 0 0 1px rgba(201,168,106,.16), 0 8px 60px rgba(201,168,106,.14); }
  .vayu-ig-frame:hover { box-shadow: 0 40px 80px rgba(0,0,0,.6), 0 0 0 1px rgba(245,217,138,.35), 0 10px 70px rgba(201,168,106,.26); }
  .vayu-ig-frame:focus-visible { outline: 2px solid ${GOLD_BRIGHT}; outline-offset: 5px; }
  .vayu-ig-ring { position: absolute; inset: -60%; animation: vayu-ig-spin 11s linear infinite;
    background: conic-gradient(from 0deg, ${GOLD}, ${GOLD_BRIGHT} 16%, ${ACCENT} 36%, ${GOLD} 52%, ${GOLD_BRIGHT} 76%, ${GOLD}); }
  .vayu-ig-card { position: absolute; inset: 2px; border-radius: 22px; overflow: hidden; background: ${NAVY}; isolation: isolate; }

  .vayu-ig-img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; transform: scale(1.06); animation: vayu-ig-kenburns 28s ease-in-out infinite alternate; }
  .vayu-ig[data-entered="false"] .vayu-ig-img, .vayu-ig[data-entered="false"] .vayu-ig-art { clip-path: circle(0% at 50% 100%); }
  .vayu-ig[data-entered="true"] .vayu-ig-img, .vayu-ig[data-entered="true"] .vayu-ig-art { clip-path: circle(150% at 50% 100%); transition: clip-path 1.7s cubic-bezier(.16,1,.3,1); }

  .vayu-ig-art { position: absolute; inset: 0; background:
    radial-gradient(120% 80% at 18% 8%, rgba(126,184,212,.30), transparent 55%), radial-gradient(100% 80% at 92% 92%, rgba(201,168,106,.34), transparent 55%), linear-gradient(160deg, #111b30, ${NAVY} 62%, #121a2c); }
  .vayu-ig-art i { position: absolute; display: block; filter: blur(22px); mix-blend-mode: screen; border-radius: 42% 58% 63% 37% / 40% 45% 55% 60%; animation: vayu-ig-morph 13s ease-in-out infinite, vayu-ig-drift 20s ease-in-out infinite; }
  .vayu-ig-art i:nth-child(1) { width: 70%; height: 46%; left: -10%; top: 6%;  background: rgba(201,168,106,.55); }
  .vayu-ig-art i:nth-child(2) { width: 62%; height: 40%; right: -12%; top: 34%; background: rgba(126,184,212,.42); animation-delay: -4s, -8s; }
  .vayu-ig-art i:nth-child(3) { width: 52%; height: 34%; left: 14%; top: 52%;  background: rgba(245,217,138,.34); animation-delay: -8s, -2s; }
  .vayu-ig-medallion { position: absolute; left: 50%; top: 36%; width: 92px; height: 92px; margin: -46px 0 0 -46px; border-radius: 50%; display: grid; place-items: center; padding: 2px; overflow: hidden;
    box-shadow: 0 0 0 8px rgba(201,168,106,.08), 0 14px 40px rgba(0,0,0,.5); }
  .vayu-ig-medallion::before { content: ''; position: absolute; inset: -50%; background: conic-gradient(from 0deg, ${GOLD}, ${GOLD_BRIGHT}, ${ACCENT}, ${GOLD}); animation: vayu-ig-spin 9s linear infinite; }
  .vayu-ig-medallion > span { position: relative; width: 100%; height: 100%; border-radius: 50%; background: ${NAVY}; display: grid; place-items: center; }

  .vayu-ig-scrim { position: absolute; left: 0; right: 0; bottom: 0; height: 64%; pointer-events: none; background: linear-gradient(to top, rgba(10,14,24,.97) 0%, rgba(10,14,24,.80) 40%, transparent 100%); }
  .vayu-ig-waves { position: absolute; left: 0; right: 0; bottom: 0; height: 24%; overflow: hidden; pointer-events: none; }
  .vayu-ig-wave { position: absolute; left: 0; bottom: 0; width: 200%; height: 100%; will-change: transform; }
  .vayu-ig-wave:nth-child(1) { animation: vayu-ig-wave 15s linear infinite reverse; opacity: .9; }
  .vayu-ig-wave:nth-child(2) { animation: vayu-ig-wave 10s linear infinite;         opacity: .9; height: 88%; }
  .vayu-ig-wave:nth-child(3) { animation: vayu-ig-wave 7s  linear infinite;         height: 72%; }

  .vayu-ig-inset { position: absolute; inset: 9px; border-radius: 16px; border: 1px solid rgba(245,217,138,.26); pointer-events: none; }
  .vayu-ig-sheen { position: absolute; inset: 0; pointer-events: none; mix-blend-mode: screen; transform: translateX(-130%);
    background: linear-gradient(115deg, transparent 36%, rgba(245,217,138,.20) 47%, rgba(255,255,255,.30) 50%, rgba(245,217,138,.16) 53%, transparent 64%); animation: vayu-ig-sheen 8s ease-in-out infinite 2.4s; }
  .vayu-ig-glint { position: absolute; inset: 0; pointer-events: none; opacity: 0; transition: opacity .35s ease; mix-blend-mode: soft-light;
    background: radial-gradient(280px circle at var(--ig-mx, 50%) var(--ig-my, 30%), rgba(255,244,214,.55), transparent 62%); }
  .vayu-ig-frame:hover .vayu-ig-glint { opacity: 1; }

  .vayu-ig-top { position: absolute; left: 18px; right: 18px; top: 18px; display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .vayu-ig-pill { display: inline-flex; align-items: center; gap: 8px; padding: 6px 11px 6px 9px; border-radius: 999px; background: rgba(10,14,24,.55); border: 1px solid rgba(245,217,138,.30);
    -webkit-backdrop-filter: blur(8px); backdrop-filter: blur(8px); color: #fff; font-family: ${MONO}; font-size: 10.5px; letter-spacing: .5px; }
  .vayu-ig-tag { display: inline-flex; align-items: center; gap: 7px; font-family: ${MONO}; font-size: 10px; letter-spacing: 2.2px; text-transform: uppercase; color: ${GOLD_BRIGHT}; text-shadow: 0 1px 8px rgba(0,0,0,.6); }
  .vayu-ig-tag i { width: 6px; height: 6px; border-radius: 50%; background: ${GOLD_BRIGHT}; box-shadow: 0 0 0 0 rgba(245,217,138,.6); animation: vayu-ig-pulse 2.4s ease-out infinite; }
  .vayu-ig-cap { position: absolute; left: 20px; right: 20px; bottom: 20px; }
  .vayu-ig-date { font-family: ${MONO}; font-size: 10.5px; letter-spacing: 1.8px; text-transform: uppercase; color: ${GOLD}; margin-bottom: 8px; }
  .vayu-ig-text { font-family: Georgia, serif; font-style: italic; font-size: 13.5px; line-height: 1.5; color: rgba(255,255,255,.94); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .vayu-ig-open { margin-top: 12px; display: inline-flex; align-items: center; gap: 8px; font-family: ${MONO}; font-size: 10.5px; letter-spacing: 1.8px; text-transform: uppercase; color: ${GOLD_BRIGHT}; }
  .vayu-ig-open svg { transition: transform .3s ease; }
  .vayu-ig-frame:hover .vayu-ig-open svg { transform: translateX(4px); }

  .vayu-ig[data-active="false"] *, .vayu-ig[data-active="false"] *::before { animation-play-state: paused !important; }

  @keyframes vayu-ig-spin { to { transform: rotate(360deg); } }
  @keyframes vayu-ig-morph {
    0%, 100% { border-radius: 42% 58% 63% 37% / 40% 45% 55% 60%; }
    33%      { border-radius: 63% 37% 41% 59% / 55% 62% 38% 45%; }
    66%      { border-radius: 38% 62% 52% 48% / 62% 38% 62% 38%; }
  }
  @keyframes vayu-ig-drift {
    0%, 100% { transform: translate3d(0, 0, 0) rotate(0deg) scale(1); }
    25%      { transform: translate3d(7%, -6%, 0) rotate(40deg) scale(1.10); }
    50%      { transform: translate3d(-5%, 8%, 0) rotate(110deg) scale(.94); }
    75%      { transform: translate3d(-8%, -3%, 0) rotate(200deg) scale(1.06); }
  }
  @keyframes vayu-ig-wave { to { transform: translateX(-50%); } }
  @keyframes vayu-ig-kenburns { from { transform: scale(1.06) translate(0, 0); } to { transform: scale(1.15) translate(-1.5%, -1.2%); } }
  @keyframes vayu-ig-sheen { 0% { transform: translateX(-130%); } 34%, 100% { transform: translateX(130%); } }
  @keyframes vayu-ig-pulse { 0% { box-shadow: 0 0 0 0 rgba(245,217,138,.6); } 70%, 100% { box-shadow: 0 0 0 8px rgba(245,217,138,0); } }
  @keyframes vayu-ig-foil { 0%, 100% { background-position: 0% 0; } 50% { background-position: 100% 0; } }

  .vayu-ig { display: flex; flex-direction: column; width: 100%; max-width: 340px; min-width: 0; margin: 0 auto; }
  .vayu-ig-follow { align-self: center; display: inline-flex; align-items: center; gap: 9px; margin-top: 20px; padding: 9px 17px; border: 1px solid rgba(201,168,106,.45); border-radius: 999px; background: rgba(22,31,51,.55);
    color: #fff; font-family: ${MONO}; font-size: 11px; letter-spacing: 1.2px; text-decoration: none; transition: border-color .25s ease, color .25s ease, transform .25s ease; }
  .vayu-ig-follow:hover { border-color: ${GOLD_BRIGHT}; color: ${GOLD_BRIGHT}; transform: translateY(-2px); }
  .vayu-ig-follow:focus-visible, .vayu-ig-chip:focus-visible, .vayu-pile-card:focus-visible { outline: 2px solid ${GOLD_BRIGHT}; outline-offset: 3px; }

  /* Layout: X card | X earlier | heading | Instagram earlier | Instagram card, mirrored and equal. Folds to two columns, then one. */
  .vayu-social { position: relative; }
  .vayu-social-grid { position: relative; display: grid; align-items: center; column-gap: 18px; row-gap: 34px;
    grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr) minmax(0, 1.1fr) minmax(0, 1fr) minmax(0, 1.55fr); grid-template-areas: "xcard xpile head ipile icard"; }
  .vayu-social-grid[data-x="false"] { grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) minmax(0, 1.55fr); grid-template-areas: "head ipile icard"; }
  .vayu-col { min-width: 0; position: relative; z-index: 1; }
  .vayu-a-head { grid-area: head; min-width: 0; } .vayu-a-xcard { grid-area: xcard; } .vayu-a-xpile { grid-area: xpile; } .vayu-a-icard { grid-area: icard; } .vayu-a-ipile { grid-area: ipile; }
  @media (max-width: 1040px) {
    .vayu-social-grid, .vayu-social-grid[data-x="false"] { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); column-gap: 28px; }
    .vayu-social-grid { grid-template-areas: "head head" "xcard icard" "xpile ipile"; }
    .vayu-social-grid[data-x="false"] { grid-template-areas: "head head" "icard ipile"; }
  }
  @media (max-width: 640px) {
    .vayu-social-grid, .vayu-social-grid[data-x="false"] { grid-template-columns: minmax(0, 1fr); row-gap: 26px; }
    .vayu-social-grid { grid-template-areas: "head" "xcard" "xpile" "icard" "ipile"; }
    .vayu-social-grid[data-x="false"] { grid-template-areas: "head" "icard" "ipile"; }
  }

  /* Earlier posts: a small overlapping cascade, newest nearest its card, each older one a little smaller and dimmer. */
  .vayu-pile { display: flex; flex-direction: column; align-items: center; gap: 14px; min-width: 0; }
  .vayu-pile-label { font-family: ${MONO}; font-size: 10px; letter-spacing: 2.2px; text-transform: uppercase; color: rgba(255,255,255,.62); text-align: center; }
  .vayu-pile-list { list-style: none; margin: 0; padding: 0; width: 100%; display: flex; align-items: center; }
  .vayu-pile[data-side="right"] .vayu-pile-list { flex-direction: row-reverse; }
  .vayu-pile-list li { position: relative; flex: none; width: 49%; transform: scale(calc(1 - var(--i) * .06)); filter: brightness(calc(1 - var(--i) * .13));
    transition: transform .35s cubic-bezier(.16,1,.3,1), filter .35s ease; }
  .vayu-pile[data-side="left"] .vayu-pile-list li + li { margin-left: -32%; }
  .vayu-pile[data-side="right"] .vayu-pile-list li + li { margin-right: -32%; }
  .vayu-pile-list li.vayu-pile-slot { pointer-events: none; }
  .vayu-pile-list li:hover, .vayu-pile-list li:focus-within { z-index: 30 !important; transform: translateY(-8px) scale(1.06); filter: none; }
  .vayu-pile-card { position: relative; display: block; aspect-ratio: 4 / 5; border-radius: 10px; overflow: hidden; border: 1px solid rgba(201,168,106,.38); background: #111b30; box-shadow: 0 12px 26px rgba(0,0,0,.5); }
  .vayu-pile-card img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .vayu-pile-date { position: absolute; left: 0; right: 0; bottom: 0; padding: 16px 6px 6px; text-align: center; font-family: ${MONO}; font-size: 9px; letter-spacing: 1.2px; text-transform: uppercase; color: ${GOLD_BRIGHT};
    background: linear-gradient(to top, rgba(10,14,24,.92), transparent); opacity: 0; transition: opacity .25s ease; }
  .vayu-pile-card:hover .vayu-pile-date, .vayu-pile-card:focus-visible .vayu-pile-date { opacity: 1; }
  .vayu-pile-ghost { border-style: dashed; border-color: rgba(201,168,106,.26); background: rgba(22,31,51,.30); box-shadow: none; }
  .vayu-pile-note { font-family: ${MONO}; font-size: 10.5px; letter-spacing: 1.4px; color: rgba(255,255,255,.55); }
  @media (max-width: 1040px) {
    .vayu-pile { margin: 0 auto; width: min(100%, 220px); }
    .vayu-pile[data-side="right"] .vayu-pile-list { flex-direction: row; }
    .vayu-pile[data-side="right"] .vayu-pile-list li + li { margin-right: 0; margin-left: -32%; }
  }

  /* Centre heading: slow, soft haze behind the title (decorative; paused off screen and under reduced motion). */
  .vayu-cloud-head { position: relative; display: grid; place-items: center; text-align: center; min-height: 250px; }
  .vayu-cloud-text { position: relative; z-index: 2; padding: 0 4px; }
  .vayu-cloud { position: absolute; inset: -30% -62%; pointer-events: none; z-index: 0; -webkit-mask-image: radial-gradient(ellipse closest-side at 50% 50%, #000 34%, transparent 100%); mask-image: radial-gradient(ellipse closest-side at 50% 50%, #000 34%, transparent 100%); }
  .vayu-cloud-layer { position: absolute; inset: 0; will-change: transform; }
  .vayu-cloud-layer svg { display: block; width: 100%; height: 100%; }
  .vayu-cloud-layer[data-n="1"] { opacity: .8; animation: vayu-cloud-a 48s ease-in-out infinite alternate; }
  .vayu-cloud-layer[data-n="2"] { opacity: .55; mix-blend-mode: screen; animation: vayu-cloud-b 64s ease-in-out infinite alternate; }
  .vayu-cloud-glow { position: absolute; inset: 24% 26%; border-radius: 50%; background: radial-gradient(closest-side, rgba(245,217,138,.16), transparent); filter: blur(10px); }
  .vayu-social[data-inview="false"] .vayu-cloud-layer { animation-play-state: paused; }
  @keyframes vayu-cloud-a { from { transform: translate3d(-3%, 1.5%, 0) scale(1.08); } to { transform: translate3d(3%, -1.5%, 0) scale(1.14); } }
  @keyframes vayu-cloud-b { from { transform: translate3d(3%, -1%, 0) scale(1.12); } to { transform: translate3d(-3%, 2%, 0) scale(1.06); } }
  @media (max-width: 1040px) { .vayu-cloud-head { min-height: 150px; } .vayu-cloud { inset: -34% -4%; } }

  .vayu-ig-also { margin-top: 48px; display: grid; justify-items: center; gap: 14px; }
  .vayu-also-label { font-family: ${MONO}; font-size: 10.5px; letter-spacing: 2.4px; text-transform: uppercase; color: ${GOLD}; }
  .vayu-ig-chip { display: inline-flex; align-items: center; gap: 9px; padding: 10px 16px; border: 1px solid rgba(201,168,106,.38); border-radius: 999px; background: rgba(22,31,51,0.55); color: rgba(255,255,255,0.86);
    font-family: ${MONO}; font-size: 12px; letter-spacing: .8px; text-decoration: none; transition: border-color .25s ease, color .25s ease, transform .25s ease; }
  .vayu-ig-chip:hover { border-color: ${GOLD}; color: #fff; transform: translateY(-2px); }

  @media (prefers-reduced-motion: reduce) {
    .vayu-social .vayu-ig-chip:hover, .vayu-social .vayu-ig-follow:hover, .vayu-social .vayu-pile-list li:hover, .vayu-social .vayu-pile-list li:focus-within { transform: none !important; }
    .vayu-social *, .vayu-social *::before { animation: none !important; transition: none !important; }
    .vayu-ig *, .vayu-ig *::before { animation: none !important; transition: none !important; }
    .vayu-ig .vayu-ig-img, .vayu-ig .vayu-ig-art { clip-path: none !important; }
    .vayu-ig .vayu-ig-frame { transform: none !important; }
  }
`;

function formatDate(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

const postTitle = (p, fallback) => {
  const parts = String((p && p.caption) || '').split(/\n+/).map((t) => t.trim()).filter((t) => t && !t.startsWith('#'));
  return parts[0] || fallback;
};

const X_STATUS_RE = /^https:\/\/(?:x|twitter)\.com\/[A-Za-z0-9_]{1,15}\/status\/\d+\/?$/;
const localImage = (v) => typeof v === 'string' && v.startsWith('/') && !v.startsWith('//');

/**
 * The X side of the Social section, from the X entry in social.json. Same shape as Instagram's: a latest post and a few earlier ones.
 *  - latestPost: { url, image, caption, date, sameAsInstagram }. "sameAsInstagram": true copies image, caption and date from Instagram's latest post
 *    (the two accounts carry the same posts). url is the post's x.com/<handle>/status/<id> link; until it is set the card links to the profile instead.
 *  - earlierPosts: [{ url, image, caption, date }], url must be a status link, image a local /path; newest first.
 * Returns null when there is no X account, and the section then shows Instagram only.
 */
export function xFeed(social = socialData, ig = igData) {
  const acc = socialAccounts(social).find((a) => a.platform === 'x');
  if (!acc) return null;
  const lp = acc.latestPost || {};
  const same = lp.sameAsInstagram === true && ig && ig.latestPost ? ig.latestPost : null;
  const pick = (k) => lp[k] || (same ? same[k] : '') || '';
  const latest = {
    url: X_STATUS_RE.test(String(lp.url || '')) ? String(lp.url) : '',
    image: localImage(pick('image')) ? pick('image') : '',
    caption: String(pick('caption')), date: String(pick('date')), alt: lp.alt,
  };
  const earlier = (acc.earlierPosts || []).filter((p) => p && X_STATUS_RE.test(String(p.url || '')) && localImage(p.image) && p.url !== latest.url).slice(0, PILE_MAX);
  const handle = acc.handle || acc.url.split('/').filter(Boolean).pop() || '';
  return { platform: 'x', handle, profileUrl: acc.url, latest, earlier, requireUrl: false };
}

function PlatformGlyph({ platform, size = 14, color = 'currentColor' }) {
  return platform === 'x' ? <SocialGlyph platform="x" size={size} color={color} /> : <InstagramGlyph size={size} color={color} />;
}
const platformName = (platform) => (platform === 'x' ? 'X' : 'Instagram');

/** One platform's latest-post card: the framed 4:5 poster with caption, plus a Follow link under it. */
function PostCard({ feed, root }) {
  const { platform, handle, profileUrl, latest, requireUrl } = feed;
  const name = platformName(platform);
  const configured = !!(latest && latest.image && (!requireUrl || latest.url));
  const [imgOk, setImgOk] = useState(true);
  const showPost = configured && imgOk;
  const postLink = showPost && latest.url ? latest.url : '';
  const href = postLink || profileUrl;
  const date = showPost ? formatDate(latest.date) : null;
  const caption = showPost ? (latest.caption || '').trim() : '';

  const stageRef = useRef(null);
  const raf = useRef(0);
  const reduced = useRef(false);
  const [entered, setEntered] = useState(false);
  const [active, setActive] = useState(false);

  useEffect(() => {
    reduced.current = !!(typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    const el = stageRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') { setEntered(true); setActive(true); return undefined; }
    const io = new IntersectionObserver(([e]) => { setActive(e.isIntersecting); if (e.isIntersecting) setEntered(true); }, { root: root || null, threshold: 0.2 });
    io.observe(el);
    return () => io.disconnect();
  }, [root]);

  useEffect(() => () => cancelAnimationFrame(raf.current), []);

  const onPointerMove = (e) => {
    if ((e.pointerType && e.pointerType !== 'mouse') || reduced.current) return;
    const el = stageRef.current;
    if (!el) return;
    const { clientX, clientY } = e;
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(() => {
      const r = el.getBoundingClientRect();
      const px = (clientX - r.left) / r.width;
      const py = (clientY - r.top) / r.height;
      el.style.setProperty('--ig-ry', `${((px - 0.5) * 7).toFixed(2)}deg`);
      el.style.setProperty('--ig-rx', `${((0.5 - py) * 7).toFixed(2)}deg`);
      el.style.setProperty('--ig-mx', `${(px * 100).toFixed(1)}%`);
      el.style.setProperty('--ig-my', `${(py * 100).toFixed(1)}%`);
    });
  };
  const onPointerLeave = () => {
    cancelAnimationFrame(raf.current);
    const el = stageRef.current;
    if (!el) return;
    ['--ig-rx', '--ig-ry'].forEach((k) => el.style.setProperty(k, '0deg'));
    el.style.setProperty('--ig-mx', '50%'); el.style.setProperty('--ig-my', '30%');
  };

  const label = postLink ? `Open the latest ${name} post by @${handle} (opens in a new tab)` : `Open @${handle} on ${name} (opens in a new tab)`;
  const alt = showPost ? (latest.alt || caption.slice(0, 140) || `Latest ${name} post from @${handle}`) : '';

  return (
    <div className="vayu-ig" data-platform={platform} data-entered={entered ? 'true' : 'false'} data-active={active ? 'true' : 'false'} data-ig-mode={showPost ? 'post' : 'follow'}>
      <div className="vayu-ig-stage" ref={stageRef} onPointerMove={onPointerMove} onPointerLeave={onPointerLeave}>
        <div className="vayu-ig-blobs" aria-hidden="true"><i className="vayu-ig-blob" /><i className="vayu-ig-blob" /><i className="vayu-ig-blob" /><i className="vayu-ig-blob" /></div>
        <a className="vayu-ig-frame" href={href} target="_blank" rel="noopener noreferrer" aria-label={label}>
          <span className="vayu-ig-ring" aria-hidden="true" />
          <div className="vayu-ig-card">
            {showPost ? (
              <img className="vayu-ig-img" src={latest.image} alt={alt} width="1080" height="1350" decoding="async" onError={() => setImgOk(false)} />
            ) : (
              <div className="vayu-ig-art" aria-hidden="true">
                <i /><i /><i />
                <div className="vayu-ig-medallion"><span><img src="/logo.png" alt="" width="46" height="46" style={{ display: 'block', opacity: 0.95 }} /></span></div>
              </div>
            )}
            <div className="vayu-ig-scrim" aria-hidden="true" />
            <div className="vayu-ig-waves" aria-hidden="true">
              {[['rgba(201,168,106,0.30)'], ['rgba(126,184,212,0.26)'], ['rgba(10,14,24,0.96)']].map(([fill], i) => (
                <svg key={i} className="vayu-ig-wave" viewBox="0 0 2400 120" preserveAspectRatio="none"><path d={WAVE} fill={fill} /></svg>
              ))}
            </div>
            <div className="vayu-ig-inset" aria-hidden="true" />
            <div className="vayu-ig-sheen" aria-hidden="true" />
            <div className="vayu-ig-glint" aria-hidden="true" />
            {['tl', 'tr', 'bl', 'br'].map((p) => <Corner key={p} pos={p} />)}

            <div className="vayu-ig-top">
              <span className="vayu-ig-pill"><PlatformGlyph platform={platform} size={13} color="#fff" />@{handle}</span>
              <span className="vayu-ig-tag"><i />{showPost ? 'Latest' : 'Follow'}</span>
            </div>
            <div className="vayu-ig-cap">
              {date && <div className="vayu-ig-date">{date}</div>}
              {showPost && caption
                ? <div className="vayu-ig-text">{caption}</div>
                : <div className="vayu-ig-text">{showPost ? `The latest from @${handle}.` : `Follow @${handle} for updates from Vayu.`}</div>}
              <div className="vayu-ig-open">
                {showPost ? `View on ${name}` : `Open ${name}`}
                <svg width="16" height="10" viewBox="0 0 16 10" fill="none" aria-hidden="true"><path d="M1 5h13M10 1l4 4-4 4" stroke={GOLD_BRIGHT} strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
              </div>
            </div>
          </div>
        </a>
      </div>
      <a className="vayu-ig-follow" href={profileUrl} target="_blank" rel="noopener noreferrer" aria-label={`Follow @${handle} on ${name} (opens in a new tab)`}>
        <PlatformGlyph platform={platform} size={14} />
        Follow @{handle}
      </a>
    </div>
  );
}

/** Earlier posts as a small cascade of overlapping cards. side="left" fans out to the right (newest nearest the card on its left), "right" mirrors it. */
function Pile({ feed, side }) {
  const [failed, setFailed] = useState({});
  const name = platformName(feed.platform);
  const items = feed.earlier.filter((p) => !failed[p.url]);
  const slots = Math.max(items.length, 3);
  return (
    <div className="vayu-pile" data-side={side} data-platform={feed.platform} data-empty={items.length ? 'false' : 'true'}>
      <div className="vayu-pile-label">Earlier on {name}</div>
      <ul className="vayu-pile-list">
        {items.map((p, i) => {
          const title = postTitle(p, `${name} post`);
          const when = formatDate(p.date);
          return (
            <li key={p.url} style={{ '--i': i, zIndex: slots - i }}>
              <a className="vayu-pile-card" href={p.url} target="_blank" rel="noopener noreferrer" title={title}
                aria-label={`Open earlier ${name} post: ${title}${when ? `, ${when}` : ''} (opens in a new tab)`}>
                <img src={p.image} alt="" width="120" height="150" loading="lazy" decoding="async" onError={() => setFailed((f) => ({ ...f, [p.url]: true }))} />
                {when && <span className="vayu-pile-date">{when}</span>}
              </a>
            </li>
          );
        })}
        {/* Faint empty slots behind the real cards keep both piles the same shape until there are three posts each. */}
        {Array.from({ length: slots - items.length }, (_, k) => (
          <li key={`ghost${k}`} aria-hidden="true" className="vayu-pile-slot" style={{ '--i': items.length + k, zIndex: slots - items.length - k }}><span className="vayu-pile-card vayu-pile-ghost" /></li>
        ))}
      </ul>
      <div className="vayu-pile-note" aria-hidden={items.length ? 'true' : undefined} style={{ visibility: items.length ? 'hidden' : 'visible' }}>More soon</div>
    </div>
  );
}

/** Centre heading: a soft, slowly drifting haze (fractal noise tinted gold and steel blue, faded at the edges) behind the title. Decorative only. */
function CloudHeading({ isMobile, uid }) {
  const layer = (n, id, freq, seed, rgb, a, b) => (
    <div className="vayu-cloud-layer" data-n={n}>
      <svg width="100%" height="100%" preserveAspectRatio="none" focusable="false">
        <filter id={id} x="0" y="0" width="100%" height="100%" colorInterpolationFilters="sRGB">
          <feTurbulence type="fractalNoise" baseFrequency={freq} numOctaves="4" seed={seed} />
          <feColorMatrix type="matrix" values={`0 0 0 0 ${rgb[0]}  0 0 0 0 ${rgb[1]}  0 0 0 0 ${rgb[2]}  0 0 0 ${a} ${b}`} />
        </filter>
        <rect width="100%" height="100%" filter={`url(#${id})`} />
      </svg>
    </div>
  );
  return (
    <div className="vayu-cloud-head">
      <div className="vayu-cloud" aria-hidden="true">
        {layer(1, `${uid}a`, '0.009 0.016', 7, [0.80, 0.68, 0.44], 2.3, -0.95)}
        {layer(2, `${uid}b`, '0.007 0.013', 19, [0.49, 0.72, 0.83], 2.1, -0.92)}
        <div className="vayu-cloud-glow" />
      </div>
      <div className="vayu-cloud-text">
        <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 3, color: GOLD, textTransform: 'uppercase', marginBottom: 10 }}>Social</div>
        <h2 id="vayu-ig-title" style={{ fontFamily: 'Georgia, serif', fontWeight: 400, fontSize: isMobile ? 30 : 36, color: '#fff', margin: '0 0 12px', lineHeight: 1.15, textShadow: '0 2px 18px rgba(10,14,24,.7)' }}>
          What&rsquo;s <span className="vayu-ig-foil">new</span>
        </h2>
        <div style={{ fontFamily: MONO, fontSize: 12, color: 'rgba(255,255,255,0.78)', lineHeight: 1.7, letterSpacing: 0.3, textShadow: '0 1px 10px rgba(10,14,24,.8)' }}>
          The latest from Vayu, on X and Instagram.
        </div>
      </div>
    </div>
  );
}

export default function InstagramShowcase({ isMobile = false, root = null, data = igData, social = socialData }) {
  const ig = { platform: 'instagram', handle: data.handle, profileUrl: data.profileUrl, latest: data.latestPost || {}, earlier: earlierPosts(data), requireUrl: true };
  const x = xFeed(social, data);
  const others = socialAccounts(social).filter((a) => a.platform !== 'x');
  const uid = useId().replace(/[^a-zA-Z0-9]/g, '');
  const rootRef = useRef(null);
  const [inView, setInView] = useState(true);
  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return undefined;
    const io = new IntersectionObserver(([e]) => setInView(e.isIntersecting), { root: root || null, threshold: 0 });
    io.observe(el);
    return () => io.disconnect();
  }, [root]);

  return (
    <div ref={rootRef} className="vayu-social" data-inview={inView ? 'true' : 'false'}>
      <style>{CSS}</style>
      <div className="vayu-social-grid" data-x={x ? 'true' : 'false'}>
        <div className="vayu-a-head"><CloudHeading isMobile={isMobile} uid={uid} /></div>
        {x && <div className="vayu-col vayu-a-xcard"><PostCard feed={x} root={root} /></div>}
        {x && <div className="vayu-col vayu-a-xpile"><Pile feed={x} side="left" /></div>}
        <div className="vayu-col vayu-a-icard"><PostCard feed={ig} root={root} /></div>
        <div className="vayu-col vayu-a-ipile"><Pile feed={ig} side="right" /></div>
      </div>

      {others.length > 0 && (
        <div className="vayu-ig-also">
          <div className="vayu-also-label">Also find us on</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, justifyContent: 'center' }}>
            {others.map((a) => (
              <a key={a.url} className="vayu-ig-chip" href={a.url} target="_blank" rel="noopener noreferrer" aria-label={`${a.name}, opens in a new tab`}>
                <SocialGlyph platform={a.platform} size={16} />
                <span>{a.handle ? `${a.label} \u00b7 @${a.handle}` : a.label}</span>
              </a>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
