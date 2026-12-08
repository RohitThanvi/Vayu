/**
 * LandingPage.jsx
 * Single-page landing experience shown by AppGate.jsx before the main
 * app. Home/About/Contact sections live on one page, navigated by
 * smooth-scrolling to anchors (no router library). Sign In/Sign Up is
 * a modal overlay (glass-blur backdrop) triggered by the navbar/hero
 * buttons — not a permanent section — closed by clicking outside,
 * Escape, or the close button.
 *
 * Animation/interactivity, all vanilla (no animation library):
 * - IntersectionObserver-driven nav-link highlighting AND scroll-reveal
 *   (fade+rise) on About/Contact content as it enters view
 * - A scroll-position parallax on the hero background (plain scroll
 *   listener + rAF throttling) layered with an independent, always-
 *   running CSS Ken Burns zoom/pan for a "living" backdrop even before
 *   the user scrolls
 * - CSS-only star twinkle, card hover lift/glow, button hover states
 *
 * `root` for every IntersectionObserver here must be the actual
 * scrolling container (see scrollContainerRef below), not the default
 * viewport — this page runs its own internal scroll because the main
 * app's body is position:fixed (a fixed-viewport map tool) and can't
 * scroll at all. Getting this wrong previously made scroll-linked
 * features silently never fire.
 */

import { useState, useEffect, useRef, useCallback } from 'react';
import { useIsMobile } from '../hooks/useIsMobile';
import HeroEarth from './HeroEarth';
import InstagramShowcase, { SocialFooterLinks } from './InstagramShowcase';

// Account system (signup/login/password-reset) is disabled for the MVP
// tier-picker pivot — see banner comments below and in AppGate.jsx /
// auth_endpoints.py. Flip this to restore the reset-password link flow.
const RESET_PASSWORD_ENABLED = false;

const S = {
  bg: '#0a0e18', surface: 'rgba(22,31,51,0.88)', surface2: '#161f33', surface3: '#1c2740', border: '#3a4258', borderLight: '#4a5570',
  // Bumped from 0.5/0.75 — the old text3 sat around ~5:1 contrast on this
  // background, which reads as "washed out" for small mono body copy even
  // though it technically cleared AA. text2/text3 raised so descriptive
  // copy stays legible without going full white (keeps the muted terminal
  // mood); text4 is for genuinely decorative/tertiary labels only.
  text: '#ffffff', text2: 'rgba(255,255,255,0.86)', text3: 'rgba(255,255,255,0.68)', text4: 'rgba(255,255,255,0.5)',
  gold: '#c9a86a', goldBright: '#f5d98a', goldDim: 'rgba(201,168,106,0.55)', accent: '#7eb8d4',
  mono: "'JetBrains Mono','Courier New',monospace",
};

const SECTIONS = [['home', 'Home'], ['about', 'About'], ['tiers', 'Tiers'], ['social', 'Social'], ['founder', 'Developer'], ['contact', 'Contact']];

// Short feature bullets per tier, for the new landing-page Tiers section
// (SERVICE_OPTIONS itself stays as-is — still used by TierPickerModal —
// this is additive detail keyed by the same `id`).
const TIER_DETAILS = {
  business: ['Maritime & aviation live tracking', 'Commodity & market prices', 'Chokepoint risk scoring', 'Orbital (3D globe) view', 'Satellite analysis on any AOI'],
  agri: ['Composite 0-100 agri risk score', 'Drought & groundwater trend', 'Mandi (crop market) prices', 'Irrigation advisory', 'Crop-stage & extent mapping'],
  remote_sensing: ['23 Spectra remote-sensing tools', 'Spectral indices, SAR, LULC, terrain', 'ML classification + accuracy assessment', 'Change detection & burn severity', 'GeoTIFF export + PDF reports'],
  full: ['Every Business panel', 'Every Agri panel', 'Every Remote Sensing tool', 'Nothing hidden or gated'],
};

// Per-tier identity for the landing-page Tiers cards only (the picker modal
// keeps the shared gold look). Each entry: main accent (label, bullets, hover
// border, button hover), a rgb triplet of the same colour for translucent
// washes, and an optional second colour for the top-edge gradient.
// Business = maritime blue + muted gold, Agri = earth green,
// Remote Sensing = satellite cyan, Full Terminal = gold.
const TIER_ACCENTS = {
  business:       { main: '#6f9fd1', rgb: '111,159,209', second: '#c9a86a' },
  agri:           { main: '#8fbf6a', rgb: '143,191,106', second: '#8fbf6a' },
  remote_sensing: { main: '#5fd4e6', rgb: '95,212,230',  second: '#5fd4e6' },
  full:           { main: '#f5d98a', rgb: '245,217,138', second: '#c9a86a' },
};

const STATS = [
  { n: '9+', label: 'Fixed satellite analysis metrics', icon: 'M4 17l5-5 3 3 6-8M4 17V7M4 17h16' },
  { n: '10+', label: 'Live data sources fused into one feed', icon: 'M4 6a8 3 0 0016 0 8 3 0 00-16 0zM4 6v6a8 3 0 0016 0V6M4 12v6a8 3 0 0016 0v-6' },
  { n: '24/7', label: 'Automated monitoring & daily reports', icon: 'M12 7v5l3 3M12 21a9 9 0 100-18 9 9 0 000 18z' },
  { n: '1', label: 'Terminal for every domain — sea, sky, soil, markets', icon: 'M3 12h4l2-7 4 14 2-7h6' },
];

const FLOW = [
  { title: 'Live Sources', desc: 'Satellite imagery, AIS/ADS-B feeds, weather & AQI stations, commodity markets, gov. agri data', icon: 'M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z' },
  { title: 'Fusion & Scoring', desc: 'Composite risk scores, trend detection, correlation & anomaly flags, LLM narrative summaries', icon: 'M12 2a10 10 0 100 20 10 10 0 000-20zM12 6v6l4 2' },
  { title: 'One Terminal', desc: 'Unified map, dashboards, alerts and scheduled email reports — no context switching', icon: 'M3 5h18v13a2 2 0 01-2 2H5a2 2 0 01-2-2V5zM3 9h18' },
];

const FEATURES = [
  { title: 'Satellite Analysis', desc: 'Vegetation, drought, flood, fire, deforestation & more — 9 fixed metrics plus open-ended AI research on any AOI.', img: '/screenshots/analyze-maritime.jpg' },
  { title: 'Weather & Air Quality', desc: 'Live temperature, wind, pressure overlays, and real-time CPCB air quality across India.', img: '/screenshots/weather-layers.jpg' },
  { title: 'Agricultural Intelligence', desc: 'A composite 0-100 risk score fusing vegetation stress, drought, and soil moisture into one plain-language read.', img: '/screenshots/agri-dashboard.jpg' },
  { title: 'Orbital Tracking', desc: 'Live aircraft and satellite positions rendered on an interactive 3D globe.', img: '/screenshots/orbital-view.jpg' },
];

// Data-source badge strip for About — a quick-scan "where the numbers
// actually come from" graphic, since that's a real trust signal for a
// product whose whole pitch is fusing many feeds into one read.
const DATA_SOURCES = [
  { name: 'Google Earth Engine', desc: 'Satellite imagery & analysis' },
  { name: 'USGS', desc: 'Terrain, seismic & water data' },
  { name: 'NASA FIRMS', desc: 'Active fire detection' },
  { name: 'GDELT', desc: 'Global news & event tone' },
  { name: 'ACLED', desc: 'Conflict events & forecasts' },
  { name: 'AISStream', desc: 'Live vessel positions' },
  { name: 'adsb.lol', desc: 'Live aircraft positions' },
  { name: 'CelesTrak', desc: 'Satellite orbital data' },
];

// One shared stylesheet for everything that needs a real CSS animation
// or :hover state — inline style objects can't express either, so
// this is the one place this file breaks from inline styles.
const GlobalStyle = () => (
  <style>{`
    @keyframes vayu-spin { to { transform: rotate(360deg); } }
    @keyframes vayu-kenburns {
      0%   { transform: scale(1.06) translate(0%, 0%); }
      50%  { transform: scale(1.16) translate(-1.2%, -1%); }
      100% { transform: scale(1.06) translate(0%, 0%); }
    }
    @keyframes vayu-modal-fade-in { from { opacity: 0; } to { opacity: 1; } }
    @keyframes vayu-modal-pop-in { from { opacity: 0; transform: scale(0.94) translateY(8px); } to { opacity: 1; transform: scale(1) translateY(0); } }
    .vayu-hero-bg { animation: vayu-kenburns 34s ease-in-out infinite; }
    .vayu-feature-card { transition: transform 0.25s ease, box-shadow 0.25s ease, border-color 0.25s ease; transform-style: preserve-3d; }
    .vayu-feature-card:hover { border-color: #c9a86a66; box-shadow: 0 22px 50px rgba(0,0,0,0.55), 0 4px 16px rgba(201,168,106,0.12); }
    .vayu-feature-card:hover .vayu-feature-img { transform: scale(1.06); }
    .vayu-feature-img { transition: transform 0.4s ease; }
    .vayu-nav-btn { transition: color 0.2s ease; position: relative; }
    .vayu-nav-btn::after {
      content: ''; position: absolute; left: 0; right: 0; bottom: -6px; height: 2px;
      background: #c9a86a; transform: scaleX(0); transform-origin: center;
      transition: transform 0.25s ease;
    }
    .vayu-nav-btn:hover { color: #f5d98a !important; }
    .vayu-nav-btn:hover::after { transform: scaleX(1); }
    .vayu-cta-primary { transition: transform 0.2s ease, box-shadow 0.2s ease; }
    .vayu-cta-primary:hover { transform: translateY(-2px); box-shadow: 0 8px 28px rgba(201,168,106,0.45); }
    .vayu-cta-secondary { transition: border-color 0.2s ease, color 0.2s ease; }
    .vayu-cta-secondary:hover { border-color: #c9a86a; color: #f5d98a; }
    .vayu-stat-card { transition: border-color 0.25s ease, transform 0.25s ease; }
    .vayu-stat-card:hover { border-color: #c9a86a55; transform: translateY(-3px); }
    .vayu-tier-card { transition: border-color 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease; position: relative; overflow: hidden; }
    .vayu-tier-card::before {
      content: ''; position: absolute; top: 0; left: 0; right: 0; height: 3px;
      background: linear-gradient(90deg, var(--tier-main), var(--tier-second));
    }
    .vayu-tier-card:hover { border-color: rgba(var(--tier-rgb), 0.55) !important; transform: translateY(-3px); box-shadow: 0 14px 34px rgba(0,0,0,0.45), 0 2px 14px rgba(var(--tier-rgb), 0.14); }
    .vayu-tier-card .vayu-tier-enter { transition: border-color 0.2s ease, color 0.2s ease, background 0.2s ease; }
    .vayu-tier-card .vayu-tier-enter:hover { border-color: var(--tier-main); color: var(--tier-main); background: rgba(var(--tier-rgb), 0.08); }
    .vayu-founder-links a { transition: border-color 0.2s ease, color 0.2s ease; }
    .vayu-founder-links a:hover { border-color: #c9a86a; color: #f5d98a; }
    .vayu-pfp-img { transition: transform 0.4s cubic-bezier(0.16,1,0.3,1), box-shadow 0.4s ease, filter 0.4s ease; }
    .vayu-pfp-wrap::before {
      content: ''; position: absolute; inset: -5px; border-radius: 50%;
      background: conic-gradient(from 0deg, #c9a86a, #f5d98a, #7eb8d4, #c9a86a);
      opacity: 0; transform: scale(0.82) rotate(0deg); filter: blur(5px);
      transition: opacity 0.4s ease, transform 0.6s ease; z-index: 0;
      animation: vayu-pfp-spin 6s linear infinite paused;
    }
    .vayu-pfp-wrap:hover::before { opacity: 0.9; transform: scale(1) rotate(0deg); animation-play-state: running; }
    .vayu-pfp-wrap:hover .vayu-pfp-img { transform: scale(1.07); filter: saturate(1.2) brightness(1.06); box-shadow: 0 0 26px rgba(201,168,106,0.5); }
    @keyframes vayu-pfp-spin { from { transform: scale(1) rotate(0deg); } to { transform: scale(1) rotate(360deg); } }
    .vayu-tier-option { transition: border-color 0.2s ease, transform 0.2s ease, background 0.2s ease; }
    .vayu-tier-option:hover { border-color: #c9a86a99; background: rgba(201,168,106,0.08); transform: translateY(-3px); }
    .vayu-flow-node { transition: opacity 0.4s ease; }
    input::placeholder, textarea::placeholder { color: rgba(255,255,255,0.4); }
    /* Ambient backdrop — carries the hero's "still in space" feeling
       down through About/Tiers/Developer/Contact instead of those
       sections dropping to flat black. Fixed (not absolute), so it
       reads as a constant skybox behind the page rather than content
       that scrolls — two very soft, wide gradient glows (echoing the
       hero's gold/cyan palette) plus a barely-there star scatter and
       one thin orbital ring watermark. Every layer stays under ~0.07
       opacity on purpose: this should read as ambiance on second
       glance, not a background image, and never compete with text
       contrast. z-index -1 keeps it behind all normal content while
       still painting above the page's own flat background color. */
    .vayu-ambient-backdrop {
      position: fixed; inset: 0; z-index: -1; pointer-events: none; overflow: hidden;
      background:
        radial-gradient(ellipse 900px 700px at 84% 6%, rgba(212,175,55,0.09), transparent 60%),
        radial-gradient(ellipse 800px 900px at 6% 72%, rgba(56,189,248,0.06), transparent 65%),
        radial-gradient(1.3px 1.3px at 12% 18%, rgba(255,255,255,0.5), transparent 60%),
        radial-gradient(1px 1px at 68% 42%, rgba(255,255,255,0.4), transparent 60%),
        radial-gradient(1.5px 1.5px at 40% 78%, rgba(255,255,255,0.42), transparent 60%),
        radial-gradient(1px 1px at 85% 88%, rgba(255,255,255,0.35), transparent 60%),
        radial-gradient(1.2px 1.2px at 25% 55%, rgba(255,255,255,0.38), transparent 60%),
        radial-gradient(1px 1px at 55% 12%, rgba(255,255,255,0.3), transparent 60%);
      background-repeat: no-repeat, no-repeat, repeat, repeat, repeat, repeat, repeat, repeat;
      background-size: 100% 100%, 100% 100%, 260px 260px, 320px 320px, 240px 240px, 300px 300px, 280px 280px, 340px 340px;
    }
    /* Cursor-follow ambient glow — the "every mouse movement does
       something" touch, applied page-wide rather than just in the
       hero. Deliberately faint (0.07 alpha) and additive (screen
       blend) so it reads as ambiance, not a spotlight — it should
       never fight with text contrast. */
    .vayu-cursor-glow {
      position: fixed; inset: 0; pointer-events: none; z-index: 2;
      background: radial-gradient(560px circle at var(--mx, 50%) var(--my, 40%), rgba(201,168,106,0.07), transparent 68%);
      mix-blend-mode: screen;
    }
  `}</style>
);

// Subtle mouse-tracked 3D tilt, shared by feature cards and the auth
// card. Kept small (max ~5-6deg) and spring-eased back to flat on
// leave — enough to read as "real" depth on hover, not a gimmick.
function useTilt(maxDeg = 5) {
  const ref = useRef(null);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const onMouseMove = useCallback((e) => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const px = (e.clientX - r.left) / r.width - 0.5;
    const py = (e.clientY - r.top) / r.height - 0.5;
    setTilt({ x: py * -maxDeg, y: px * maxDeg });
  }, [maxDeg]);
  const onMouseLeave = useCallback(() => setTilt({ x: 0, y: 0 }), []);
  return { ref, tilt, onMouseMove, onMouseLeave };
}

function TiltCard({ children, style, className }) {
  const { ref, tilt, onMouseMove, onMouseLeave } = useTilt(5);
  return (
    <div style={{ perspective: 900 }}>
      <div ref={ref} onMouseMove={onMouseMove} onMouseLeave={onMouseLeave} className={className}
        style={{ ...style, transform: `rotateX(${tilt.x}deg) rotateY(${tilt.y}deg) translateZ(0)` }}>
        {children}
      </div>
    </div>
  );
}

function Icon({ path, size = 20, color = S.gold }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d={path} />
    </svg>
  );
}

// Understated disclosure for the data-source list — a plain text link
// with a thin underline and a slow-rotating chevron, not a boxed
// "accordion" button. Expand/collapse is CSS-only via
// grid-template-rows: 0fr -> 1fr on the wrapper (no JS height
// measurement, no snap), which is what keeps the motion reading as
// deliberate rather than a UI-kit default.
function DataSourcesDisclosure({ isMobile }) {
  const [open, setOpen] = useState(false);
  return (
    <div style={{ marginBottom: isMobile ? 44 : 64 }}>
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        style={{
          display: 'inline-flex', alignItems: 'center', gap: 7, background: 'none', cursor: 'pointer',
          border: 'none', borderBottom: `1px solid ${open ? S.gold : S.borderLight}`, padding: '0 0 5px',
          fontFamily: S.mono, fontSize: 11, letterSpacing: 2, textTransform: 'uppercase', color: open ? S.goldBright : S.text3,
          transition: 'color 0.4s ease, border-color 0.4s ease',
        }}
      >
        Data sources
        <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
          style={{ transition: 'transform 0.45s cubic-bezier(0.22,1,0.36,1)', transform: open ? 'rotate(180deg)' : 'rotate(0deg)' }}>
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      <div style={{ display: 'grid', gridTemplateRows: open ? '1fr' : '0fr', transition: 'grid-template-rows 0.55s cubic-bezier(0.22,1,0.36,1)' }}>
        <div style={{ overflow: 'hidden' }}>
          <div style={{ display: 'grid', gridTemplateColumns: isMobile ? 'repeat(2, 1fr)' : 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10, paddingTop: 18 }}>
            {DATA_SOURCES.map((d) => (
              <div key={d.name} style={{ border: `1px solid ${S.border}`, borderRadius: 6, padding: '10px 12px', background: S.surface2 }}>
                <div style={{ fontFamily: S.mono, fontSize: 11.5, color: S.text, marginBottom: 3 }}>{d.name}</div>
                <div style={{ fontFamily: S.mono, fontSize: 10, color: S.text3 }}>{d.desc}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

// Scroll-reveal wrapper: fades + rises into place the first time it
// enters the viewport, then stays (disconnects its own observer —
// this is a one-time entrance, not a repeat-on-every-scroll effect).
function Reveal({ children, delay = 0, root, variant = 'rise' }) {
  const ref = useRef(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) { setVisible(true); observer.disconnect(); }
      },
      { root, threshold: 0.15 }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [root]);

  const hiddenTransform = variant === 'scale' ? 'translateY(34px) scale(0.94)' : 'translateY(28px)';

  return (
    <div ref={ref} style={{
      opacity: visible ? 1 : 0,
      transform: visible ? 'translateY(0) scale(1)' : hiddenTransform,
      filter: variant === 'scale' ? (visible ? 'blur(0px)' : 'blur(6px)') : 'none',
      transition: `opacity 0.7s cubic-bezier(0.16,1,0.3,1) ${delay}s, transform 0.7s cubic-bezier(0.16,1,0.3,1) ${delay}s, filter 0.7s ease ${delay}s`,
      willChange: 'opacity, transform',
    }}>
      {children}
    </div>
  );
}

// Section-level enter/exit choreography — distinct from Reveal above
// (which is a one-shot, per-item entrance that never disconnects its
// visible state once triggered). SectionFX instead keeps observing for
// the section's whole lifetime, so it also settles back toward its
// hidden state as the section leaves the viewport in either direction —
// a section you scroll past recedes the same way it arrived, rather
// than snapping away. Each variant is deliberately slow (0.95-1.2s),
// eased with no overshoot/bounce, and moves at most ~24px — restrained
// on purpose, so five different sections read as one composed, serene
// page rather than five separate animation demos.
const SECTION_VARIANTS = {
  // About — a curtain gently lifting: rises and settles, recedes the
  // same way. The most "default/dignified" of the five.
  curtain: {
    hidden: { opacity: 0, transform: 'translateY(30px) scale(0.99)' },
    shown: { opacity: 1, transform: 'translateY(0) scale(1)' },
    duration: '1.1s', easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
  },
  // Tiers — a slow unfurl from a slightly contracted state, like a
  // scroll or map being opened out flat. Fitting for a section that's
  // itself laid out as a set of cards to compare.
  unfurl: {
    hidden: { opacity: 0, transform: 'scale(0.965)' },
    shown: { opacity: 1, transform: 'scale(1)' },
    duration: '1.15s', easing: 'cubic-bezier(0.19, 1, 0.22, 1)',
  },
  // Developer — a quiet lateral drift, like a page turning open from
  // the left rather than rising from below; visually distinguishes
  // the one section that's a personal note rather than a product pitch.
  drift: {
    hidden: { opacity: 0, transform: 'translateX(-24px)' },
    shown: { opacity: 1, transform: 'translateX(0)' },
    duration: '1s', easing: 'cubic-bezier(0.25, 1, 0.5, 1)',
  },
  // Contact — resolves into focus rather than rising or unfolding; a
  // closing section coming clear, fitting as the page's final ask.
  glow: {
    hidden: { opacity: 0, filter: 'blur(7px)', transform: 'translateY(16px)' },
    shown: { opacity: 1, filter: 'blur(0px)', transform: 'translateY(0)' },
    duration: '1.2s', easing: 'ease-out',
  },
  // Footer — the smallest, quietest move of the five; a hairline
  // settle, not a statement.
  hairline: {
    hidden: { opacity: 0, transform: 'translateY(10px)' },
    shown: { opacity: 1, transform: 'translateY(0)' },
    duration: '0.9s', easing: 'ease-out',
  },
};

function SectionFX({ variant, root, children, style }) {
  const ref = useRef(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // No disconnect() — stays alive for the section's whole lifetime so
    // it can also settle back toward "hidden" on exit, not just fire
    // once on the way in.
    const observer = new IntersectionObserver(
      ([entry]) => setVisible(entry.isIntersecting),
      { root, threshold: 0.12 }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [root]);

  const v = SECTION_VARIANTS[variant];
  const state = visible ? v.shown : v.hidden;
  return (
    <div ref={ref} style={{
      ...style,
      opacity: state.opacity,
      transform: state.transform,
      filter: state.filter || 'none',
      transition: `opacity ${v.duration} ${v.easing}, transform ${v.duration} ${v.easing}, filter ${v.duration} ${v.easing}`,
      willChange: 'opacity, transform, filter',
    }}>
      {children}
    </div>
  );
}

// ============================================================================
// PasswordField + AuthCard — DISABLED (commented out, not deleted) for the MVP
// pivot to the three-service picker. See TierPickerModal below for the
// replacement flow, and the matching backend banner in auth_endpoints.py.
// ============================================================================
/*
function PasswordField({ label, value, onChange, onEnter }) {
  const [visible, setVisible] = useState(false);
  return (
    <div>
      <div style={{ fontFamily: S.mono, fontSize: 10, letterSpacing: 1, color: S.text3, marginBottom: 5, textTransform: 'uppercase' }}>{label}</div>
      <div style={{ position: 'relative' }}>
        <input type={visible ? 'text' : 'password'} value={value} onChange={e => onChange(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && onEnter && onEnter()}
          style={{ width: '100%', boxSizing: 'border-box', background: 'rgba(0,0,0,0.3)', border: `1px solid ${S.border}`, borderRadius: 3, color: S.text, fontFamily: S.mono, fontSize: 13, padding: '10px 40px 10px 11px' }} />
        <button type="button" onClick={() => setVisible(v => !v)} tabIndex={-1}
          style={{ position: 'absolute', right: 6, top: '50%', transform: 'translateY(-50%)', background: 'none', border: 'none', color: S.text3, fontFamily: S.mono, fontSize: 10, letterSpacing: 0.5, cursor: 'pointer', padding: '4px 6px', textTransform: 'uppercase' }}>
          {visible ? 'HIDE' : 'SHOW'}
        </button>
      </div>
    </div>
  );
}

function AuthCard({ apiUrl, onAuthenticated }) {
  const [mode, setMode] = useState('login');   // 'login' | 'signup' | 'forgot'
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState(null);
  const [info, setInfo] = useState(null);

  const submit = async () => {
    setError(null); setInfo(null);
    if (mode === 'forgot') {
      if (!email.trim()) return;
      setStatus('loading');
      try {
        const resp = await fetch(`${apiUrl}/api/v1/auth/forgot-password`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: email.trim() }),
        });
        const data = await resp.json();
        setInfo(data.message || 'If that email is registered, a reset link has been sent.');
      } catch {
        setError('Something went wrong — please try again.');
      } finally {
        setStatus('idle');
      }
      return;
    }
    if (!email.trim() || !password) return;
    setStatus('loading');
    try {
      const resp = await fetch(`${apiUrl}/api/v1/auth/${mode}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim(), password }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || 'Something went wrong.');
      onAuthenticated(data.token, data.email);
    } catch (e) {
      setError(e.message);
      setStatus('idle');
    }
  };

  return (
    <div>
      {mode !== 'forgot' && (
        <div style={{ display: 'flex', gap: 6, marginBottom: 22 }}>
          {['login', 'signup'].map(m => (
            <button key={m} onClick={() => { setMode(m); setError(null); setInfo(null); }}
              style={{
                flex: 1, padding: '8px', fontFamily: S.mono, fontSize: 11, letterSpacing: 1.5, textTransform: 'uppercase',
                cursor: 'pointer', background: mode === m ? 'rgba(201,168,106,0.12)' : 'transparent',
                border: `1px solid ${mode === m ? S.gold : S.border}`, color: mode === m ? S.gold : S.text3,
              }}>
              {m === 'login' ? 'Log In' : 'Sign Up'}
            </button>
          ))}
        </div>
      )}
      {mode === 'forgot' && (
        <div style={{ fontFamily: S.mono, fontSize: 12, letterSpacing: 1, color: S.gold, marginBottom: 18, textTransform: 'uppercase' }}>Reset Password</div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <div style={{ fontFamily: S.mono, fontSize: 10, letterSpacing: 1, color: S.text3, marginBottom: 5, textTransform: 'uppercase' }}>Email</div>
          <input type="email" value={email} onChange={e => setEmail(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && submit()}
            style={{ width: '100%', boxSizing: 'border-box', background: 'rgba(0,0,0,0.3)', border: `1px solid ${S.border}`, borderRadius: 3, color: S.text, fontFamily: S.mono, fontSize: 13, padding: '10px 11px' }} />
        </div>

        {mode !== 'forgot' && (
          <PasswordField label="Password" value={password} onChange={setPassword} onEnter={submit} />
        )}

        {mode === 'login' && (
          <button type="button" onClick={() => { setMode('forgot'); setError(null); setInfo(null); }}
            style={{ alignSelf: 'flex-end', background: 'none', border: 'none', color: S.text3, fontFamily: S.mono, fontSize: 10.5, letterSpacing: 0.5, cursor: 'pointer', padding: 0, textDecoration: 'underline' }}>
            Forgot password?
          </button>
        )}

        {error && <div style={{ fontFamily: S.mono, fontSize: 11.5, color: '#ff7a45' }}>{error}</div>}
        {info && <div style={{ fontFamily: S.mono, fontSize: 11.5, color: '#4a7c59' }}>{info}</div>}

        <button onClick={submit} disabled={status === 'loading'}
          style={{
            marginTop: 6, padding: '11px', fontFamily: S.mono, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase',
            background: `linear-gradient(180deg, ${S.goldBright}, ${S.gold})`, border: 'none', borderRadius: 4,
            color: '#0a0e18', fontWeight: 700, cursor: status === 'loading' ? 'wait' : 'pointer',
            opacity: status === 'loading' ? 0.7 : 1,
          }}>
          {status === 'loading' ? '...' : mode === 'login' ? 'ENTER TERMINAL' : mode === 'signup' ? 'CREATE ACCOUNT' : 'SEND RESET LINK'}
        </button>

        {mode === 'forgot' && (
          <button type="button" onClick={() => { setMode('login'); setError(null); setInfo(null); }}
            style={{ background: 'none', border: 'none', color: S.text3, fontFamily: S.mono, fontSize: 10.5, letterSpacing: 0.5, cursor: 'pointer', padding: 0 }}>
            &larr; Back to login
          </button>
        )}
      </div>
    </div>
  );
}

// Shared card shell for the auth modal / reset-password view — real
// satellite imagery (reusing the hero photo) instead of the starfield,
// with a subtle mouse-tracked 3D tilt for some depth without being
// gimmicky. `onClose` button is explicitly stacked ABOVE the content
// wrapper (zIndex 2 vs 1) — previously they were both zIndex:1, so the
// content div (later in DOM, same z-index) silently ate every click on
// the × since equal z-index falls back to DOM order.
*/

function SpaceCard({ children, onClose, width = 380, padding = '32px 28px' }) {
  const { ref: cardRef, tilt, onMouseMove, onMouseLeave } = useTilt(4);

  return (
    <div style={{ perspective: 1200 }}>
      <div ref={cardRef} onMouseMove={onMouseMove} onMouseLeave={onMouseLeave} style={{
        position: 'relative', width, maxWidth: '100%', borderRadius: 10, overflow: 'hidden',
        border: `1px solid ${S.gold}55`, boxShadow: '0 0 60px rgba(201,168,106,0.15), 0 30px 70px rgba(0,0,0,0.65)',
        transform: `rotateX(${tilt.x}deg) rotateY(${tilt.y}deg)`, transformStyle: 'preserve-3d',
        transition: 'transform 0.3s ease',
      }}>
        <div style={{
          position: 'absolute', inset: 0, backgroundImage: 'url(/hero-satellite.jpg)', backgroundSize: 'cover',
          backgroundPosition: 'center', transform: 'translateZ(-1px) scale(1.05)',
        }} />
        <div style={{
          position: 'absolute', inset: 0,
          background: `linear-gradient(160deg, rgba(10,14,24,0.94) 0%, rgba(10,14,24,0.9) 45%, rgba(22,31,51,0.93) 100%)`,
        }} />
        {onClose && (
          <button onClick={onClose} aria-label="Close" type="button"
            style={{ position: 'absolute', top: 10, right: 12, background: 'rgba(10,14,24,0.4)', border: 'none', borderRadius: '50%', width: 30, height: 30, color: S.text2, fontSize: 20, lineHeight: 1, cursor: 'pointer', zIndex: 2 }}>
            &times;
          </button>
        )}
        <div style={{ position: 'relative', zIndex: 1, padding }}>
          {children}
        </div>
      </div>
    </div>
  );
}

const SERVICE_OPTIONS = [
  {
    id: 'business', label: 'Vayu Business', tagline: 'Markets & global movement',
    desc: 'Maritime & aviation tracking, commodity prices, orbital view, satellite analysis.',
    icon: 'M3 3v18h18M7 15l4-6 4 4 5-9',
  },
  {
    id: 'agri', label: 'Vayu Agri', tagline: 'Land, water & yield risk',
    desc: 'Drought dashboard, mandi prices, air quality, agri watchlist, satellite analysis.',
    icon: 'M12 22s8-6.5 8-13a8 8 0 10-16 0c0 6.5 8 13 8 13z',
  },
  {
    id: 'remote_sensing', label: 'Vayu Remote Sensing', tagline: 'Spectral, radar & terrain science',
    desc: 'Spectral indices, SAR backscatter, terrain, land cover, snow cover — direct scientific access.',
    icon: 'M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z',
  },
  {
    id: 'full', label: 'Full Terminal', tagline: 'Everything, unified',
    desc: 'Every panel — Business, Agri, and Remote Sensing combined, nothing hidden.',
    icon: 'M4 4h16v16H4zM4 12h16M12 4v16',
  },
];

// Replaces AuthModal for the MVP: no login, just pick which slice of
// the terminal to enter. Reuses SpaceCard for the same satellite-photo/
// blur/3D-tilt shell the auth modal had, so the visual language stays
// consistent even though there's no form anymore.
function TierPickerModal({ onSelect, onClose, isMobile }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div onClick={onClose} style={{
      position: 'fixed', inset: 0, zIndex: 300, display: 'flex', alignItems: isMobile ? 'flex-start' : 'center', justifyContent: 'center',
      padding: isMobile ? '28px 12px' : 20, overflowY: 'auto', WebkitOverflowScrolling: 'touch',
      background: 'rgba(10,14,24,0.55)', backdropFilter: 'blur(14px)', WebkitBackdropFilter: 'blur(14px)',
      animation: 'vayu-modal-fade-in 0.2s ease',
    }}>
      <div onClick={e => e.stopPropagation()} style={{ animation: 'vayu-modal-pop-in 0.25s ease', width: 760, maxWidth: '100%', display: 'flex', justifyContent: 'center' }}>
        <SpaceCard onClose={onClose} width={760} padding={isMobile ? '24px 18px' : '32px 28px'}>
          <div style={{ fontFamily: S.mono, fontSize: 11, letterSpacing: 3, color: S.gold, textTransform: 'uppercase', marginBottom: 6, textAlign: 'center' }}>
            Choose your terminal
          </div>
          <div style={{ fontFamily: 'Georgia, serif', fontSize: isMobile ? 17 : 20, color: S.text, marginBottom: 20, textAlign: 'center' }}>
            Which slice of Vayu do you need?
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fit, minmax(155px, 1fr))', gap: 12 }}>
            {SERVICE_OPTIONS.map((opt) => (
              <button key={opt.id} onClick={() => onSelect(opt.id)} className="vayu-tier-option" style={{
                textAlign: 'left', cursor: 'pointer', background: 'rgba(22,31,51,0.7)', border: `1px solid ${S.border}`,
                borderRadius: 8, padding: '16px 14px', color: S.text, fontFamily: S.mono,
              }}>
                <Icon path={opt.icon} size={20} />
                <div style={{ fontSize: 13.5, color: S.goldBright, marginTop: 10, marginBottom: 4, letterSpacing: 0.3 }}>{opt.label}</div>
                <div style={{ fontSize: 10.5, color: S.text3, letterSpacing: 0.6, textTransform: 'uppercase', marginBottom: 8 }}>{opt.tagline}</div>
                <div style={{ fontSize: 11.5, color: S.text2, lineHeight: 1.55 }}>{opt.desc}</div>
              </button>
            ))}
          </div>
        </SpaceCard>
      </div>
    </div>
  );
}

// ============================================================================
// AuthModal + ResetPasswordCard — DISABLED (commented out, not deleted), same
// reason as PasswordField/AuthCard above. SpaceCard (just above this block) is
// kept active — it's reused as the shell for TierPickerModal.
// ============================================================================
/*
function AuthModal({ apiUrl, onAuthenticated, onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div onClick={onClose} style={{
      position: 'fixed', inset: 0, zIndex: 300, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 20,
      background: 'rgba(10,14,24,0.55)', backdropFilter: 'blur(14px)', WebkitBackdropFilter: 'blur(14px)',
      animation: 'vayu-modal-fade-in 0.2s ease',
    }}>
      <div onClick={e => e.stopPropagation()} style={{ animation: 'vayu-modal-pop-in 0.25s ease' }}>
        <SpaceCard onClose={onClose}>
          <AuthCard apiUrl={apiUrl} onAuthenticated={onAuthenticated} />
        </SpaceCard>
      </div>
    </div>
  );
}

function ResetPasswordCard({ apiUrl, token }) {
  const [password, setPassword] = useState('');
  const [status, setStatus] = useState('idle');
  const [message, setMessage] = useState(null);
  const [ok, setOk] = useState(false);

  const submit = async () => {
    if (password.length < 8) { setMessage('Password must be at least 8 characters.'); return; }
    setStatus('loading'); setMessage(null);
    try {
      const resp = await fetch(`${apiUrl}/api/v1/auth/reset-password`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, new_password: password }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || 'Reset failed.');
      setOk(true);
      setMessage('Password updated — you can log in now.');
    } catch (e) {
      setMessage(e.message);
    } finally {
      setStatus('idle');
    }
  };

  return (
    <SpaceCard>
      <div style={{ fontFamily: S.mono, fontSize: 12, letterSpacing: 1, color: S.gold, marginBottom: 18, textTransform: 'uppercase' }}>Set New Password</div>
      {!ok ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <PasswordField label="New Password" value={password} onChange={setPassword} onEnter={submit} />
          {message && <div style={{ fontFamily: S.mono, fontSize: 11.5, color: '#ff7a45' }}>{message}</div>}
          <button onClick={submit} disabled={status === 'loading'}
            style={{ marginTop: 6, padding: '11px', fontFamily: S.mono, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase', background: `linear-gradient(180deg, ${S.goldBright}, ${S.gold})`, border: 'none', borderRadius: 4, color: '#0a0e18', fontWeight: 700, cursor: status === 'loading' ? 'wait' : 'pointer' }}>
            {status === 'loading' ? '...' : 'UPDATE PASSWORD'}
          </button>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ fontFamily: S.mono, fontSize: 12.5, color: '#4a7c59' }}>{message}</div>
          <button onClick={() => { window.history.replaceState({}, '', '/'); window.location.reload(); }}
            style={{ padding: '11px', fontFamily: S.mono, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase', background: `linear-gradient(180deg, ${S.goldBright}, ${S.gold})`, border: 'none', borderRadius: 4, color: '#0a0e18', fontWeight: 700, cursor: 'pointer' }}>
            GO TO LOGIN
          </button>
        </div>
      )}
    </SpaceCard>
  );
}

*/

function ContactForm({ apiUrl }) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [message, setMessage] = useState('');
  const [status, setStatus] = useState('idle');
  const [result, setResult] = useState(null);

  const submit = async () => {
    if (!name.trim() || !email.trim() || !message.trim()) return;
    setStatus('loading'); setResult(null);
    try {
      const resp = await fetch(`${apiUrl}/api/v1/auth/contact`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), email: email.trim(), message: message.trim() }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || 'Could not send message.');
      setResult({ ok: true, text: "Message sent — we'll get back to you." });
      setName(''); setEmail(''); setMessage('');
    } catch (e) {
      setResult({ ok: false, text: e.message });
    } finally {
      setStatus('idle');
    }
  };

  const inputStyle = { width: '100%', boxSizing: 'border-box', background: 'rgba(0,0,0,0.3)', border: `1px solid ${S.border}`, borderRadius: 3, color: S.text, fontFamily: S.mono, fontSize: 13, padding: '10px 11px' };

  return (
    <div style={{ maxWidth: 480, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <input placeholder="Name" value={name} onChange={e => setName(e.target.value)} style={inputStyle} />
      <input placeholder="Email" type="email" value={email} onChange={e => setEmail(e.target.value)} style={inputStyle} />
      <textarea placeholder="Message" value={message} onChange={e => setMessage(e.target.value)} rows={4} style={{ ...inputStyle, resize: 'vertical', fontFamily: S.mono }} />
      {result && <div style={{ fontFamily: S.mono, fontSize: 12, color: result.ok ? '#4a7c59' : '#ff7a45' }}>{result.text}</div>}
      <button onClick={submit} disabled={status === 'loading'}
        style={{ alignSelf: 'flex-start', padding: '10px 24px', fontFamily: S.mono, fontSize: 11, letterSpacing: 2, textTransform: 'uppercase', background: 'rgba(126,184,212,0.12)', border: `1px solid ${S.accent}`, borderRadius: 4, color: S.accent, cursor: status === 'loading' ? 'wait' : 'pointer' }}>
        {status === 'loading' ? '...' : 'SEND MESSAGE'}
      </button>
    </div>
  );
}

export default function LandingPage({ apiUrl, onSelectTier }) {
  const [activeSection, setActiveSection] = useState('home');
  const [parallaxY, setParallaxY] = useState(0);
  const [tierModalOpen, setTierModalOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const isMobile = useIsMobile(760);
  const sectionRefs = useRef({});
  const scrollContainerRef = useRef(null);
  const heroTextRef = useRef(null);

  // Reset-password mode disabled along with the rest of the account
  // system — see the AuthModal/ResetPasswordCard block above. Flip
  // RESET_PASSWORD_ENABLED to restore (kept as a named flag rather than
  // an inline literal so the disable/enable is a one-line, obvious diff).
  const resetToken = RESET_PASSWORD_ENABLED && new URLSearchParams(window.location.search).get('reset_token');

  const scrollTo = useCallback((id) => {
    sectionRefs.current[id]?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    setMobileMenuOpen(false);
  }, []);

  // Nav highlight = the last section whose top has passed a line 30% down the scroll container (at the very bottom: the last section). This replaces an
  // IntersectionObserver ("last section to reach 40% visible wins"), which mis-highlighted whenever two short sections were on screen together: with Social
  // at the top, Developer below it was 48% visible and took the highlight.
  useEffect(() => {
    const container = scrollContainerRef.current;
    if (!container) return undefined;
    let raf = 0;
    const pick = () => {
      raf = 0;
      const ids = SECTIONS.map(([id]) => id);
      const line = container.getBoundingClientRect().top + container.clientHeight * 0.3;
      let current = ids[0];
      for (const id of ids) {
        const el = sectionRefs.current[id];
        if (el && el.getBoundingClientRect().top <= line) current = id;
      }
      if (container.scrollTop > 0 && container.scrollTop + container.clientHeight >= container.scrollHeight - 2) current = ids[ids.length - 1];
      setActiveSection(current);
    };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(pick); };
    container.addEventListener('scroll', onScroll, { passive: true });
    pick();
    return () => { container.removeEventListener('scroll', onScroll); if (raf) cancelAnimationFrame(raf); };
  }, []);

  useEffect(() => {
    const container = scrollContainerRef.current;
    if (!container) return;
    let ticking = false;
    const onScroll = () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => {
        setParallaxY(container.scrollTop * 0.25);
        ticking = false;
      });
    };
    container.addEventListener('scroll', onScroll, { passive: true });
    return () => container.removeEventListener('scroll', onScroll);
  }, []);

  // Mouse-reactive ambiance — sets CSS vars for the page-wide cursor
  // glow, plus a small counter-drift on the hero headline block, both
  // via direct DOM mutation (not React state) so mouse movement never
  // triggers a re-render of the whole page — the glow and the text
  // drift are the ONLY things touched, at native pointer-move rate,
  // eased by the browser's own compositor rather than component state.
  useEffect(() => {
    const container = scrollContainerRef.current;
    if (!container || isMobile) return; // desktop-only — no pointer on touch
    let raf = null;
    const onMove = (e) => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        const nx = e.clientX / window.innerWidth;   // 0..1
        const ny = e.clientY / window.innerHeight;  // 0..1
        container.style.setProperty('--mx', `${(nx * 100).toFixed(1)}%`);
        container.style.setProperty('--my', `${(ny * 100).toFixed(1)}%`);
        if (heroTextRef.current) {
          const dx = (nx - 0.5) * -14; // opposite-direction drift = depth
          const dy = (ny - 0.5) * -8;
          heroTextRef.current.style.transform = `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px)`;
        }
        raf = null;
      });
    };
    container.addEventListener('mousemove', onMove, { passive: true });
    return () => container.removeEventListener('mousemove', onMove);
  }, [isMobile]);

  if (resetToken) {
    return (
      <div style={{ position: 'fixed', inset: 0, background: S.bg, overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <GlobalStyle />
        <ResetPasswordCard apiUrl={apiUrl} token={resetToken} />
      </div>
    );
  }

  return (
    <div ref={scrollContainerRef} style={{ position: 'fixed', inset: 0, overflowY: 'auto', overflowX: 'hidden', background: S.bg, color: S.text, scrollBehavior: 'smooth' }}>
      <GlobalStyle />
      <div className="vayu-ambient-backdrop">
        {/* Thin orbital-ring watermark — the one deliberate "Vayu" motif
            carried into the backdrop, echoing the hero's satellite pass.
            No fill, hairline stroke, ~5% opacity — a detail you notice
            on the second look, not the first. */}
        <svg width="900" height="900" viewBox="0 0 900 900" style={{ position: 'absolute', top: -220, right: -260, opacity: 0.05 }}>
          <ellipse cx="450" cy="450" rx="420" ry="175" fill="none" stroke="#D4AF37" strokeWidth="1" transform="rotate(-18 450 450)" />
        </svg>
      </div>
      <div className="vayu-cursor-glow" />

      {tierModalOpen && (
        <TierPickerModal onSelect={(tier) => { setTierModalOpen(false); onSelectTier(tier); }} onClose={() => setTierModalOpen(false)} isMobile={isMobile} />
      )}

      {/* Navbar */}
      <div style={{ position: 'fixed', top: 0, left: 0, right: 0, zIndex: 100, background: 'rgba(10,14,24,0.85)', backdropFilter: 'blur(8px)', borderBottom: `1px solid ${S.border}` }}>
        <div style={{ maxWidth: 1200, margin: '0 auto', padding: isMobile ? '12px 18px' : '14px 28px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <img src="/logo.png" alt="Vayu" width="20" height="20" style={{ display: 'block', filter: 'drop-shadow(0 0 4px rgba(201,168,106,0.4))' }} />
            <div style={{ fontFamily: S.mono, fontSize: 14, letterSpacing: 3, color: S.gold, fontWeight: 700 }}>VAYU</div>
          </div>

          {!isMobile && (
            <div style={{ display: 'flex', gap: 32, alignItems: 'center' }}>
              {SECTIONS.map(([id, label]) => (
                <button key={id} className="vayu-nav-btn" onClick={() => scrollTo(id)}
                  style={{ background: 'none', border: 'none', cursor: 'pointer', fontFamily: S.mono, fontSize: 13.5, letterSpacing: 1.5, textTransform: 'uppercase', color: activeSection === id ? S.gold : S.text3, padding: '4px 2px' }}>
                  {label}
                </button>
              ))}
              {/* Sign In / Sign Up nav button disabled along with the rest
                  of the account system — see banner comments above. */}
              <button onClick={() => setTierModalOpen(true)}
                style={{ padding: '8px 18px', fontFamily: S.mono, fontSize: 11, letterSpacing: 1.5, textTransform: 'uppercase', background: 'rgba(201,168,106,0.12)', border: `1px solid ${S.gold}`, borderRadius: 4, color: S.gold, cursor: 'pointer' }}>
                Enter Terminal
              </button>
            </div>
          )}

          {isMobile && (
            <button aria-label={mobileMenuOpen ? 'Close menu' : 'Open menu'} onClick={() => setMobileMenuOpen(o => !o)}
              style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 6, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke={S.text} strokeWidth="1.8" strokeLinecap="round">
                {mobileMenuOpen ? (
                  <path d="M5 5l14 14M19 5L5 19" />
                ) : (
                  <path d="M4 6h16M4 12h16M4 18h16" />
                )}
              </svg>
            </button>
          )}
        </div>

        {/* Mobile dropdown — simple slide/fade, no morph animation on the
            icon itself (keeps it snappy rather than fussy on a tap target
            this small). */}
        {isMobile && mobileMenuOpen && (
          <div style={{
            borderTop: `1px solid ${S.border}`, background: 'rgba(10,14,24,0.96)', backdropFilter: 'blur(8px)',
            padding: '14px 18px 18px', display: 'flex', flexDirection: 'column', gap: 4,
            animation: 'vayu-modal-fade-in 0.15s ease',
          }}>
            {SECTIONS.map(([id, label]) => (
              <button key={id} onClick={() => scrollTo(id)}
                style={{ background: 'none', border: 'none', cursor: 'pointer', textAlign: 'left', padding: '10px 2px', fontFamily: S.mono, fontSize: 15, letterSpacing: 1, textTransform: 'uppercase', color: activeSection === id ? S.gold : S.text2 }}>
                {label}
              </button>
            ))}
            <button onClick={() => { setMobileMenuOpen(false); setTierModalOpen(true); }}
              style={{ marginTop: 8, padding: '12px 18px', fontFamily: S.mono, fontSize: 12, letterSpacing: 1.5, textTransform: 'uppercase', background: 'rgba(201,168,106,0.12)', border: `1px solid ${S.gold}`, borderRadius: 4, color: S.gold, cursor: 'pointer' }}>
              Enter Terminal
            </button>
          </div>
        )}
      </div>

      {/* Home / Hero — photorealistic 3D Earth + orbiting satellite
          (HeroEarth.jsx), not a static photo. Falls back to the old
          Ken-Burns satellite photo on its own (mobile / no-WebGL). */}
      <div ref={el => sectionRefs.current.home = el} data-section="home" style={{ position: 'relative', height: '100vh', overflow: 'hidden' }}>
        <div style={{ position: 'absolute', inset: 0, transform: `translateY(${parallaxY * 0.3}px)` }}>
          <HeroEarth disabled={isMobile} />
        </div>

        <div style={{
          position: 'absolute', inset: 0, pointerEvents: 'none',
          background: 'linear-gradient(115deg, rgba(10,14,24,0.8) 0%, rgba(10,14,24,0.56) 32%, rgba(10,14,24,0.14) 62%, rgba(10,14,24,0.02) 100%)',
        }} />
        <div style={{ position: 'absolute', inset: 0, pointerEvents: 'none', background: 'linear-gradient(0deg, rgba(10,14,24,1) 0%, rgba(10,14,24,0) 18%)' }} />
        <img src="/logo.png" alt="" aria-hidden style={{
          position: 'absolute', right: '6%', bottom: '10%', width: isMobile ? 120 : 220, opacity: 0.07,
          filter: 'grayscale(0.4)', pointerEvents: 'none',
        }} />

        <div style={{
          position: 'relative', zIndex: 1, height: '100%', display: 'flex', alignItems: 'center', maxWidth: 1200, margin: '0 auto', padding: isMobile ? '0 20px' : '0 28px',
          opacity: Math.max(0, 1 - parallaxY / 260), transform: `translateY(${parallaxY * 0.15}px)`,
          pointerEvents: 'none',
        }}>
          <div ref={heroTextRef} style={{ maxWidth: 560, pointerEvents: 'auto' }}>
            <div style={{ fontFamily: S.mono, fontSize: isMobile ? 10.5 : 12, letterSpacing: isMobile ? 2 : 3, color: S.text3, textTransform: 'uppercase', marginBottom: isMobile ? 12 : 16 }}>
              Geospatial &amp; Business Intelligence
            </div>
            <h1 style={{ marginTop: 0, marginLeft: 0, marginRight: 0, fontWeight: 400, fontFamily: 'Georgia, serif', fontSize: isMobile ? 32 : 50, lineHeight: 1.18, color: S.text, marginBottom: isMobile ? 16 : 22, textShadow: '0 2px 24px rgba(0,0,0,0.6)' }}>
              One terminal for <span style={{ color: S.gold }}>everything above and around you.</span>
            </h1>
            <div style={{ fontFamily: S.mono, fontSize: isMobile ? 12.5 : 13.5, color: S.text2, lineHeight: 1.75, marginBottom: isMobile ? 26 : 34, maxWidth: 480 }}>
              Live satellite analysis, maritime &amp; aviation tracking, commodity
              markets, drought &amp; agricultural risk scoring, and global hazard
              intel — unified, live, and actionable.
            </div>
            <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}>
              <button className="vayu-cta-primary" onClick={() => setTierModalOpen(true)}
                style={{ padding: isMobile ? '13px 26px' : '14px 32px', fontFamily: S.mono, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase', background: `linear-gradient(180deg, ${S.goldBright}, ${S.gold})`, border: 'none', borderRadius: 4, color: '#0a0e18', fontWeight: 700, cursor: 'pointer', boxShadow: '0 4px 24px rgba(201,168,106,0.3)' }}>
                Enter Terminal
              </button>
              <button className="vayu-cta-secondary" onClick={() => scrollTo('about')}
                style={{ padding: isMobile ? '13px 22px' : '14px 28px', fontFamily: S.mono, fontSize: 12, letterSpacing: 2, textTransform: 'uppercase', background: 'rgba(22,31,51,0.7)', backdropFilter: 'blur(4px)', border: `1px solid ${S.borderLight}`, borderRadius: 4, color: S.text, cursor: 'pointer' }}>
                See What It Does
              </button>
            </div>
          </div>
        </div>

        <div style={{
          position: 'absolute', bottom: isMobile ? 16 : 26, left: '50%', transform: 'translateX(-50%)', zIndex: 1,
          fontFamily: S.mono, fontSize: 10, letterSpacing: 2, color: S.text3, textTransform: 'uppercase', textAlign: 'center',
          opacity: Math.max(0, 1 - parallaxY / 120),
        }}>
          <div>Scroll to explore</div>
          <div style={{ marginTop: 6, fontSize: 14 }}>&#8595;</div>
        </div>
      </div>

      {/* About */}
      <div ref={el => sectionRefs.current.about = el} data-section="about" style={{ position: 'relative', padding: isMobile ? '60px 20px' : '100px 28px', borderTop: `1px solid ${S.border}` }}>
        <SectionFX variant="curtain" root={scrollContainerRef.current}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <Reveal root={scrollContainerRef.current}>
            <div style={{ fontFamily: S.mono, fontSize: 12, letterSpacing: 3, color: S.gold, textTransform: 'uppercase', marginBottom: 8 }}>About</div>
            <div style={{ fontFamily: 'Georgia, serif', fontSize: isMobile ? 24 : 30, color: S.text, marginBottom: 18 }}>What Vayu actually does</div>
            <div style={{ fontFamily: S.mono, fontSize: 13.5, color: S.text2, lineHeight: 1.85, maxWidth: 760, marginBottom: isMobile ? 32 : 44 }}>
              Vayu fuses satellite imagery, maritime &amp; flight traffic, weather, commodity
              prices, and agricultural data into one continuously-updating picture — run as
              four focused terminals (Business, Agri, Remote Sensing, or all combined) rather
              than one sprawling dashboard. Every number traces back to a named public source
              and a stated method, not a black box.
            </div>
          </Reveal>

          {/* Data sources — collapsed by default. The list itself is
              long (8 named sources) and secondary to the pitch above,
              so it's tucked behind a plain text-link disclosure rather
              than always rendered — keeps the section scannable while
              the sourcing is still one click away for anyone who wants
              it. CSS-only expand (grid-template-rows 0fr->1fr) rather
              than a JS height measurement or a bouncy accordion icon —
              reads as restrained, not a UI-kit demo. */}
          <Reveal root={scrollContainerRef.current}>
            <DataSourcesDisclosure isMobile={isMobile} />
          </Reveal>

          {/* Stat strip — quiet infographic, same palette as the rest of
              the page (gold hairline icons on dark cards) so it reads as
              part of the design rather than a bolted-on dashboard widget. */}
          <Reveal root={scrollContainerRef.current}>
            <div style={{ display: 'grid', gridTemplateColumns: isMobile ? 'repeat(2, 1fr)' : 'repeat(auto-fit, minmax(200px, 1fr))', gap: isMobile ? 10 : 16, marginBottom: isMobile ? 44 : 64 }}>
              {STATS.map((s) => (
                <div key={s.label} className="vayu-stat-card" style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 8, padding: isMobile ? '16px 14px' : '20px 20px' }}>
                  <div style={{ marginBottom: 14 }}><Icon path={s.icon} /></div>
                  <div style={{ fontFamily: 'Georgia, serif', fontSize: 26, color: S.goldBright, marginBottom: 6 }}>{s.n}</div>
                  <div style={{ fontFamily: S.mono, fontSize: 11.5, color: S.text3, lineHeight: 1.5 }}>{s.label}</div>
                </div>
              ))}
            </div>
          </Reveal>

          {/* How it works — a simple three-step flow, connected with a
              single hairline instead of arrows/animation, to stay calm
              rather than "dashboard-y". */}
          <Reveal root={scrollContainerRef.current}>
            <div style={{ fontFamily: S.mono, fontSize: 11, letterSpacing: 2.5, color: S.text3, textTransform: 'uppercase', marginBottom: 24 }}>How it works</div>
            <div style={{ position: 'relative', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 28, marginBottom: isMobile ? 44 : 64 }}>
              {FLOW.map((f, i) => (
                <div key={f.title} className="vayu-flow-node" style={{ position: 'relative' }}>
                  <div style={{ width: 38, height: 38, borderRadius: '50%', background: S.surface2, border: `1px solid ${S.goldDim}`, display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: 16 }}>
                    <Icon path={f.icon} size={18} />
                  </div>
                  <div style={{ fontFamily: S.mono, fontSize: 13, color: S.text, marginBottom: 8, letterSpacing: 0.5 }}>
                    <span style={{ color: S.text4, marginRight: 8 }}>{String(i + 1).padStart(2, '0')}</span>{f.title}
                  </div>
                  <div style={{ fontFamily: S.mono, fontSize: 12, color: S.text3, lineHeight: 1.6, maxWidth: 320 }}>{f.desc}</div>
                </div>
              ))}
            </div>
          </Reveal>

          <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fit, minmax(260px, 1fr))', gap: isMobile ? 18 : 28 }}>
            {FEATURES.map((f, i) => (
              <Reveal key={f.title} delay={i * 0.1} root={scrollContainerRef.current}>
                <TiltCard className="vayu-feature-card" style={{ background: S.surface2, border: `1px solid ${S.border}`, borderRadius: 8, overflow: 'hidden', height: '100%' }}>
                  <div style={{ overflow: 'hidden' }}>
                    <img className="vayu-feature-img" src={f.img} alt={f.title} style={{ width: '100%', height: 160, objectFit: 'cover', display: 'block', borderBottom: `1px solid ${S.border}` }} />
                  </div>
                  <div style={{ padding: '16px 18px' }}>
                    <div style={{ fontFamily: S.mono, fontSize: 13, color: S.gold, marginBottom: 8, letterSpacing: 0.5 }}>{f.title}</div>
                    <div style={{ fontFamily: S.mono, fontSize: 12, color: S.text2, lineHeight: 1.6 }}>{f.desc}</div>
                  </div>
                </TiltCard>
              </Reveal>
            ))}
          </div>
        </div>
        </SectionFX>
      </div>

      {/* Tiers — graphical breakdown of the 4-way split (same data as
          TierPickerModal's SERVICE_OPTIONS, elaborated with a bullet
          list per tier and a direct "Enter" CTA so this section works
          as a standalone pitch, not just a teaser for the modal). */}
      <div ref={el => sectionRefs.current.tiers = el} data-section="tiers" style={{ padding: isMobile ? '60px 20px' : '100px 28px', borderTop: `1px solid ${S.border}` }}>
        <SectionFX variant="unfurl" root={scrollContainerRef.current}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <Reveal root={scrollContainerRef.current}>
            <div style={{ fontFamily: S.mono, fontSize: 12, letterSpacing: 3, color: S.gold, textTransform: 'uppercase', marginBottom: 8 }}>Tiers</div>
            <div style={{ fontFamily: 'Georgia, serif', fontSize: isMobile ? 24 : 30, color: S.text, marginBottom: 18 }}>Four terminals, one platform</div>
            <div style={{ fontFamily: S.mono, fontSize: 13.5, color: S.text2, lineHeight: 1.85, maxWidth: 760, marginBottom: isMobile ? 32 : 48 }}>
              No accounts, no paywalls, no waiting — pick a tier and you're straight into
              the terminal. Switch any time from inside the app.
            </div>
          </Reveal>
          <div style={{ display: 'grid', gridTemplateColumns: isMobile ? '1fr' : 'repeat(auto-fit, minmax(260px, 1fr))', gap: isMobile ? 16 : 20 }}>
            {SERVICE_OPTIONS.map((opt, i) => (
              <Reveal key={opt.id} delay={i * 0.1} variant="scale" root={scrollContainerRef.current}>
                {(() => {
                  const t = TIER_ACCENTS[opt.id] || { main: S.gold, rgb: '201,168,106', second: S.gold };
                  return (
                <div className="vayu-tier-card" data-tier={opt.id} style={{
                  '--tier-main': t.main, '--tier-rgb': t.rgb, '--tier-second': t.second,
                  background: `linear-gradient(180deg, rgba(${t.rgb},0.07) 0%, rgba(${t.rgb},0) 46%), ${S.surface2}`,
                  border: `1px solid ${opt.id === 'full' ? S.goldDim : S.border}`, borderRadius: 10, padding: '25px 20px 22px', height: '100%', display: 'flex', flexDirection: 'column',
                }}>
                  <div style={{ width: 40, height: 40, borderRadius: 10, display: 'flex', alignItems: 'center', justifyContent: 'center', background: `rgba(${t.rgb},0.12)`, border: `1px solid rgba(${t.rgb},0.35)` }}>
                    <Icon path={opt.icon} size={22} color={t.main} />
                  </div>
                  <div style={{ fontFamily: S.mono, fontSize: 15, color: t.main, marginTop: 14, marginBottom: 4, letterSpacing: 0.3 }}>{opt.label}</div>
                  <div style={{ fontFamily: S.mono, fontSize: 10.5, color: S.text3, letterSpacing: 0.8, textTransform: 'uppercase', marginBottom: 14 }}>{opt.tagline}</div>
                  <ul style={{ margin: 0, padding: 0, listStyle: 'none', marginBottom: 20, flex: 1 }}>
                    {(TIER_DETAILS[opt.id] || []).map((line) => (
                      <li key={line} style={{ fontFamily: S.mono, fontSize: 11.5, color: S.text2, lineHeight: 1.9, paddingLeft: 16, position: 'relative' }}>
                        <span style={{ position: 'absolute', left: 0, color: t.main }}>&#8226;</span>{line}
                      </li>
                    ))}
                  </ul>
                  <button onClick={() => onSelectTier(opt.id)} className="vayu-tier-enter" style={{
                    padding: '10px 16px', fontFamily: S.mono, fontSize: 11, letterSpacing: 1.5, textTransform: 'uppercase',
                    background: 'rgba(22,31,51,0.7)', border: `1px solid ${S.borderLight}`, borderRadius: 4, color: S.text, cursor: 'pointer', width: '100%',
                  }}>
                    Enter as {opt.label}
                  </button>
                </div>
                  );
                })()}
              </Reveal>
            ))}
          </div>
        </div>
        </SectionFX>
      </div>

      {/* Social — Instagram's latest post and earlier posts, plus any extra accounts from src/data/social.json. Deliberately ABOVE the Developer section; same
          container (maxWidth 1200), section padding and eyebrow/title styles as its neighbours. Registered in sectionRefs so the "Social" nav link scrolls
          here and highlights while it is on screen. */}
      <div ref={el => sectionRefs.current.social = el} data-section="social" style={{ position: 'relative', overflow: 'hidden', padding: isMobile ? '60px 20px' : '100px 28px', borderTop: `1px solid ${S.border}` }}>
        <SectionFX variant="unfurl" root={scrollContainerRef.current}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <Reveal root={scrollContainerRef.current}>
            <InstagramShowcase isMobile={isMobile} root={scrollContainerRef.current} />
          </Reveal>
        </div>
        </SectionFX>
      </div>

      {/* Developer */}
      <div ref={el => sectionRefs.current.founder = el} data-section="founder" style={{ padding: isMobile ? '60px 20px' : '100px 28px', borderTop: `1px solid ${S.border}` }}>
        <SectionFX variant="drift" root={scrollContainerRef.current}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <Reveal root={scrollContainerRef.current}>
            <div style={{ fontFamily: S.mono, fontSize: 12, letterSpacing: 3, color: S.gold, textTransform: 'uppercase', marginBottom: 8 }}>Developer</div>
            <div style={{ fontFamily: 'Georgia, serif', fontSize: isMobile ? 24 : 30, color: S.text, marginBottom: 30 }}>Who's building this</div>
            <div style={{ display: 'flex', flexDirection: isMobile ? 'column' : 'row', gap: isMobile ? 20 : 40, alignItems: isMobile ? 'flex-start' : 'center' }}>
              <div className="vayu-pfp-wrap" style={{ width: 96, height: 96, flexShrink: 0, position: 'relative', borderRadius: '50%' }}>
                <img src="/images/founder.jpg" alt="Rohit Thanvi" className="vayu-pfp-img" style={{
                  width: '100%', height: '100%', borderRadius: '50%', objectFit: 'cover', position: 'relative', zIndex: 1,
                  border: `1px solid ${S.goldDim}`, display: 'block',
                }} />
              </div>
              <div style={{ maxWidth: 640 }}>
                <div style={{ fontFamily: S.mono, fontSize: 16, color: S.text, marginBottom: 6 }}>Rohit Thanvi</div>
                <div style={{ fontFamily: S.mono, fontSize: 11, letterSpacing: 1.5, color: S.gold, textTransform: 'uppercase', marginBottom: 16 }}>Developer, Vayu</div>
                <div style={{ fontFamily: S.mono, fontSize: 13, color: S.text2, lineHeight: 1.85, marginBottom: 20 }}>
                  A former ISRO intern who never quite stopped looking skyward — Vayu is what came of it.
                </div>
                <div className="vayu-founder-links" style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                  {[
                    ['LinkedIn', 'https://linkedin.com/in/rohitthanvi'],
                    ['GitHub', 'https://github.com/RohitThanvi'],
                    ['Portfolio', 'https://rohitthanvi.vercel.app'],
                  ].map(([label, href]) => (
                    <a key={label} href={href} target="_blank" rel="noreferrer" style={{
                      fontFamily: S.mono, fontSize: 11, letterSpacing: 1, textTransform: 'uppercase',
                      padding: '8px 14px', border: `1px solid ${S.borderLight}`, borderRadius: 4,
                      color: S.text2, textDecoration: 'none', background: 'rgba(22,31,51,0.7)',
                    }}>
                      {label}
                    </a>
                  ))}
                </div>
              </div>
            </div>
          </Reveal>
        </div>
        </SectionFX>
      </div>


      <div ref={el => sectionRefs.current.contact = el} data-section="contact" style={{ padding: isMobile ? '60px 20px' : '100px 28px', borderTop: `1px solid ${S.border}` }}>
        <SectionFX variant="glow" root={scrollContainerRef.current}>
        <div style={{ maxWidth: 1200, margin: '0 auto' }}>
          <Reveal root={scrollContainerRef.current}>
            <div style={{ fontFamily: S.mono, fontSize: 12, letterSpacing: 3, color: S.gold, textTransform: 'uppercase', marginBottom: 8 }}>Contact</div>
            <div style={{ fontFamily: 'Georgia, serif', fontSize: isMobile ? 24 : 30, color: S.text, marginBottom: 30 }}>Get in touch</div>
            <ContactForm apiUrl={apiUrl} />
          </Reveal>
        </div>
        </SectionFX>
      </div>

      {/* Footer */}
      <div style={{ borderTop: `1px solid ${S.border}`, padding: isMobile ? '22px 20px' : '28px 28px' }}>
        <SectionFX variant="hairline" root={scrollContainerRef.current}>
        <div style={{ maxWidth: 1200, margin: '0 auto', display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center', justifyContent: isMobile ? 'center' : 'space-between', textAlign: isMobile ? 'center' : 'left' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <img src="/logo.png" alt="" width="15" height="15" style={{ display: 'block', opacity: 0.7 }} />
            <div style={{ fontFamily: S.mono, fontSize: 11, letterSpacing: 1, color: S.text3 }}>
              &copy; {new Date().getFullYear()} Rosoft. All rights reserved.
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 16, flexWrap: 'wrap' }}>
            <div style={{ fontFamily: S.mono, fontSize: 11, letterSpacing: 1, color: S.text4 }}>VAYU — Geospatial &amp; Business Intelligence</div>
            {!isMobile && <span aria-hidden="true" style={{ width: 1, height: 18, background: S.border }} />}
            <SocialFooterLinks />
          </div>
        </div>
        </SectionFX>
      </div>
    </div>
  );
}
