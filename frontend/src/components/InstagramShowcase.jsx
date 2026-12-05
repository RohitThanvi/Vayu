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
    return [{ platform, label, handle, url, name: handle ? `${label} @${handle}` : label }];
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

const POST_URL_RE = /^https:\/\/www\.instagram\.com\/(p|reel|tv)\/[A-Za-z0-9_-]+\/?$/;
/** Up to three earlier posts (newest first as listed in the file), skipping malformed entries and the featured post itself. */
export function earlierPosts(data = igData) {
  const latest = data && data.latestPost && data.latestPost.url;
  return (Array.isArray(data && data.earlierPosts) ? data.earlierPosts : [])
    .filter((p) => p && POST_URL_RE.test(String(p.url || '')) && String(p.image || '').startsWith('/instagram/') && p.url !== latest)
    .slice(0, 3);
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
  .vayu-ig-rule { width: 64px; height: 2px; border-radius: 2px; background: linear-gradient(90deg, ${GOLD_BRIGHT}, ${GOLD} 55%, transparent); margin-bottom: 20px; }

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

  .vayu-ig-top { position: absolute; left: 24px; right: 24px; top: 24px; display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .vayu-ig-pill { display: inline-flex; align-items: center; gap: 8px; padding: 6px 11px 6px 9px; border-radius: 999px; background: rgba(10,14,24,.55); border: 1px solid rgba(245,217,138,.30);
    -webkit-backdrop-filter: blur(8px); backdrop-filter: blur(8px); color: #fff; font-family: ${MONO}; font-size: 11px; letter-spacing: .6px; }
  .vayu-ig-tag { display: inline-flex; align-items: center; gap: 7px; font-family: ${MONO}; font-size: 10px; letter-spacing: 2.2px; text-transform: uppercase; color: ${GOLD_BRIGHT}; text-shadow: 0 1px 8px rgba(0,0,0,.6); }
  .vayu-ig-tag i { width: 6px; height: 6px; border-radius: 50%; background: ${GOLD_BRIGHT}; box-shadow: 0 0 0 0 rgba(245,217,138,.6); animation: vayu-ig-pulse 2.4s ease-out infinite; }
  .vayu-ig-cap { position: absolute; left: 26px; right: 26px; bottom: 26px; }
  .vayu-ig-date { font-family: ${MONO}; font-size: 10.5px; letter-spacing: 1.8px; text-transform: uppercase; color: ${GOLD}; margin-bottom: 8px; }
  .vayu-ig-text { font-family: Georgia, serif; font-style: italic; font-size: 15px; line-height: 1.5; color: rgba(255,255,255,.94); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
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

  .vayu-ig-sub { display: flex; align-items: center; gap: 12px; font-family: ${MONO}; font-size: 11px; letter-spacing: 2.4px; text-transform: uppercase; color: ${GOLD}; margin-bottom: 12px; }
  .vayu-ig-sub::after { content: ''; flex: 1; height: 1px; background: linear-gradient(90deg, rgba(201,168,106,.35), transparent); }
  .vayu-ig-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
  .vayu-ig-row { display: flex; align-items: center; gap: 14px; padding: 10px 16px 10px 10px; border: 1px solid rgba(255,255,255,0.10); border-radius: 8px; background: rgba(22,31,51,0.55); color: #fff; text-decoration: none;
    transition: border-color .25s ease, background .25s ease, transform .25s ease; }
  .vayu-ig-row:hover, .vayu-ig-row:focus-visible { border-color: rgba(201,168,106,.55); background: rgba(22,31,51,.85); transform: translateX(3px); }
  .vayu-ig-row:focus-visible, .vayu-ig-chip:focus-visible { outline: 2px solid ${GOLD_BRIGHT}; outline-offset: 3px; }
  .vayu-ig-thumb { flex: none; width: 56px; aspect-ratio: 4 / 5; border-radius: 5px; overflow: hidden; border: 1px solid rgba(201,168,106,.35); background: #111b30; }
  .vayu-ig-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .vayu-ig-rowtext { min-width: 0; flex: 1; display: grid; gap: 3px; font-family: ${MONO}; }
  .vayu-ig-rowmeta { font-size: 10.5px; letter-spacing: 1.6px; text-transform: uppercase; color: ${GOLD}; }
  .vayu-ig-rowtitle { font-size: 12.5px; letter-spacing: .5px; color: #fff; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .vayu-ig-rowbody { font-size: 11.5px; line-height: 1.6; color: rgba(255,255,255,0.68); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .vayu-ig-rowarrow { flex: none; color: ${GOLD_BRIGHT}; opacity: .8; transition: transform .25s ease; }
  .vayu-ig-row:hover .vayu-ig-rowarrow { transform: translateX(3px); }
  .vayu-ig-chip { display: inline-flex; align-items: center; gap: 9px; padding: 10px 16px; border: 1px solid rgba(201,168,106,.38); border-radius: 999px; background: rgba(22,31,51,0.55); color: rgba(255,255,255,0.86);
    font-family: ${MONO}; font-size: 12px; letter-spacing: .8px; text-decoration: none; transition: border-color .25s ease, color .25s ease, transform .25s ease; }
  .vayu-ig-chip:hover { border-color: ${GOLD}; color: #fff; transform: translateY(-2px); }

  @media (prefers-reduced-motion: reduce) {
    .vayu-ig .vayu-ig-row:hover, .vayu-ig .vayu-ig-chip:hover, .vayu-ig .vayu-ig-row:hover .vayu-ig-rowarrow { transform: none !important; }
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

export default function InstagramShowcase({ isMobile = false, root = null, data = igData, social = socialData }) {
  const { handle, profileUrl, latestPost } = data;
  const configured = !!(latestPost && latestPost.url && latestPost.image);
  const [imgOk, setImgOk] = useState(true);
  const [failedThumbs, setFailedThumbs] = useState({});
  const earlier = earlierPosts(data).filter((p) => !failedThumbs[p.url]);
  const accounts = socialAccounts(social);
  const showPost = configured && imgOk;
  const href = showPost ? latestPost.url : profileUrl;
  const date = showPost ? formatDate(latestPost.date) : null;
  const caption = showPost ? (latestPost.caption || '').trim() : '';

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

  const label = showPost ? `Open the latest Instagram post by @${handle} (opens in a new tab)` : `Open @${handle} on Instagram (opens in a new tab)`;
  const alt = showPost ? (latestPost.alt || caption.slice(0, 140) || `Latest Instagram post from @${handle}`) : '';

  return (
    <div className="vayu-ig" data-entered={entered ? 'true' : 'false'} data-active={active ? 'true' : 'false'} data-ig-mode={showPost ? 'post' : 'follow'}
      style={{ display: 'grid', gridTemplateColumns: isMobile ? 'minmax(0, 1fr)' : 'minmax(0, 1fr) auto', columnGap: 72, rowGap: 44, alignItems: 'center' }}>
      <style>{CSS}</style>

      <div className="vayu-ig-copy" style={{ minWidth: 0 }}>
        <div style={{ fontFamily: MONO, fontSize: 12, letterSpacing: 3, color: GOLD, textTransform: 'uppercase', marginBottom: 8 }}>Social</div>
        <h2 id="vayu-ig-title" style={{ fontFamily: 'Georgia, serif', fontWeight: 400, fontSize: isMobile ? 24 : 30, color: '#fff', margin: '0 0 18px', lineHeight: 1.25 }}>
          Latest from <span className="vayu-ig-foil">@{handle}</span>
        </h2>
        <div className="vayu-ig-rule" aria-hidden="true" />
        <div style={{ fontFamily: MONO, fontSize: 13.5, color: 'rgba(255,255,255,0.86)', lineHeight: 1.85, maxWidth: 520, marginBottom: 30 }}>
          Follow Vayu on Instagram for updates from the project, straight from the people building it.
        </div>
        <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}>
          <a className="vayu-cta-primary" href={profileUrl} target="_blank" rel="noopener noreferrer"
            style={{ display: 'inline-flex', alignItems: 'center', gap: 10, padding: isMobile ? '13px 24px' : '14px 30px', fontFamily: MONO, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase',
              background: `linear-gradient(180deg, ${GOLD_BRIGHT}, ${GOLD})`, border: 'none', borderRadius: 4, color: NAVY, fontWeight: 700, textDecoration: 'none' }}>
            <InstagramGlyph size={16} color={NAVY} />
            Follow @{handle}
          </a>
          {showPost && (
            <a className="vayu-cta-secondary" href={latestPost.url} target="_blank" rel="noopener noreferrer"
              style={{ display: 'inline-flex', alignItems: 'center', padding: isMobile ? '13px 22px' : '14px 28px', fontFamily: MONO, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase',
                background: 'rgba(22,31,51,0.7)', border: '1px solid #4a5570', borderRadius: 4, color: '#fff', textDecoration: 'none' }}>
              View post
            </a>
          )}
        </div>

        {earlier.length > 0 && (
          <div className="vayu-ig-earlier" style={{ marginTop: 38, maxWidth: 520 }}>
            <div className="vayu-ig-sub">Earlier posts</div>
            <ul className="vayu-ig-list">
              {earlier.map((p) => {
                const parts = String(p.caption || '').split(/\n+/).map((t) => t.trim()).filter((t) => t && !t.startsWith('#'));
                const title = parts[0] || 'Instagram post';
                const body = parts[1] || '';
                const when = formatDate(p.date);
                return (
                  <li key={p.url}>
                    <a className="vayu-ig-row" href={p.url} target="_blank" rel="noopener noreferrer" aria-label={`Open earlier Instagram post: ${title} (opens in a new tab)`}>
                      <span className="vayu-ig-thumb"><img src={p.image} alt="" width="56" height="70" loading="lazy" decoding="async" onError={() => setFailedThumbs((f) => ({ ...f, [p.url]: true }))} /></span>
                      <span className="vayu-ig-rowtext">
                        {when && <span className="vayu-ig-rowmeta">{when}</span>}
                        <span className="vayu-ig-rowtitle">{title}</span>
                        {body && <span className="vayu-ig-rowbody">{body}</span>}
                      </span>
                      <svg className="vayu-ig-rowarrow" width="16" height="10" viewBox="0 0 16 10" fill="none" aria-hidden="true"><path d="M1 5h13M10 1l4 4-4 4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
                    </a>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {accounts.length > 0 && (
          <div className="vayu-ig-also" style={{ marginTop: 34, maxWidth: 520 }}>
            <div className="vayu-ig-sub">Also find us on</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              {accounts.map((a) => (
                <a key={a.url} className="vayu-ig-chip" href={a.url} target="_blank" rel="noopener noreferrer" aria-label={`${a.name}, opens in a new tab`}>
                  <SocialGlyph platform={a.platform} size={16} />
                  <span>{a.handle ? `${a.label} \u00b7 @${a.handle}` : a.label}</span>
                </a>
              ))}
            </div>
          </div>
        )}
      </div>

      <div style={{ justifySelf: isMobile ? 'center' : 'end', width: isMobile ? 'min(100%, 380px)' : 380 }}>
        <div className="vayu-ig-stage" ref={stageRef} onPointerMove={onPointerMove} onPointerLeave={onPointerLeave}>
          <div className="vayu-ig-blobs" aria-hidden="true"><i className="vayu-ig-blob" /><i className="vayu-ig-blob" /><i className="vayu-ig-blob" /><i className="vayu-ig-blob" /></div>
          <a className="vayu-ig-frame" href={href} target="_blank" rel="noopener noreferrer" aria-label={label}>
            <span className="vayu-ig-ring" aria-hidden="true" />
            <div className="vayu-ig-card">
              {showPost ? (
                <img className="vayu-ig-img" src={latestPost.image} alt={alt} width="1080" height="1350" decoding="async" onError={() => setImgOk(false)} />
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
                <span className="vayu-ig-pill"><InstagramGlyph size={14} color="#fff" />@{handle}</span>
                <span className="vayu-ig-tag"><i />{showPost ? 'Latest' : 'Follow'}</span>
              </div>
              <div className="vayu-ig-cap">
                {date && <div className="vayu-ig-date">{date}</div>}
                {showPost && caption
                  ? <div className="vayu-ig-text">{caption}</div>
                  : <div className="vayu-ig-text">{showPost ? `The latest from @${handle}.` : `Follow @${handle} for updates from Vayu.`}</div>}
                <div className="vayu-ig-open">
                  {showPost ? 'View on Instagram' : 'Open Instagram'}
                  <svg width="16" height="10" viewBox="0 0 16 10" fill="none" aria-hidden="true"><path d="M1 5h13M10 1l4 4-4 4" stroke={GOLD_BRIGHT} strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
                </div>
              </div>
            </div>
          </a>
        </div>
      </div>
    </div>
  );
}
