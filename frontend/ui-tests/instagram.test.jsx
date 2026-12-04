import fs from 'node:fs';
import path from 'node:path';
import { act } from 'react';
import { test, mount, flush, text, q, qa, eq, ok, has, lacks } from './harness.jsx';
import InstagramShowcase, { InstagramFooterLink, InstagramGlyph } from '../src/components/InstagramShowcase.jsx';
import igData from '../src/data/instagram.json';

const PROFILE = 'https://www.instagram.com/vayu_gis/';
const POST = {
  handle: 'vayu_gis', profileUrl: PROFILE,
  latestPost: { url: 'https://www.instagram.com/p/ABC123/', image: '/instagram/latest.jpg', caption: 'Monsoon retreat over the Indo-Gangetic plain: vegetation condition by district, from Sentinel-2.', date: '2026-12-03' },
};
const root = () => process.cwd();
const read = (rel) => fs.readFileSync(path.join(root(), rel), 'utf8');
const mouse = (type, x, y) => new window.MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });

export function register() {
  test('Instagram: the default (no post configured) shows a branded Follow card, never a broken image', async () => {
    const { container } = await mount(<InstagramShowcase data={{ ...POST, latestPost: { url: '', image: '', caption: '', date: '' } }} />);
    eq(q(container, '.vayu-ig').dataset.igMode, 'follow');
    ok(!q(container, '.vayu-ig-img'), 'no photo element');
    ok(q(container, '.vayu-ig-medallion'), 'branded medallion shown instead');
    has(text(container), 'Follow @vayu_gis'); has(text(container), 'Latest from @vayu_gis'); lacks(text(container), 'View post');
    const links = qa(container, 'a');
    ok(links.length >= 2 && links.every((a) => a.getAttribute('href') === PROFILE), 'every link goes to the profile');
    ok(links.every((a) => a.target === '_blank' && /noopener/.test(a.rel) && /noreferrer/.test(a.rel)), 'external links are noopener noreferrer');
  });

  test('Instagram: a configured post shows its image, caption, date and links to the post', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} />);
    eq(q(container, '.vayu-ig').dataset.igMode, 'post');
    const img = q(container, '.vayu-ig-img');
    eq(img.getAttribute('src'), '/instagram/latest.jpg'); eq(img.getAttribute('width'), '1080'); eq(img.getAttribute('height'), '1350');   // 4:5 portrait, dimensions reserved
    has(img.getAttribute('alt'), 'Monsoon retreat');
    eq(q(container, '.vayu-ig-frame').getAttribute('href'), POST.latestPost.url);
    has(text(container), '2026'); has(text(container), 'Monsoon retreat over the Indo-Gangetic plain'); has(text(container), 'View post');
    eq(qa(container, 'a').filter((a) => a.textContent.includes('Follow @vayu_gis'))[0].getAttribute('href'), PROFILE, 'Follow still goes to the profile');
    eq(qa(container, 'a').filter((a) => a.textContent.trim() === 'View post')[0].getAttribute('href'), POST.latestPost.url);
  });

  test('Instagram: if the post image fails to load the card falls back to the Follow state and links to the profile', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} />);
    await act(async () => { q(container, '.vayu-ig-img').dispatchEvent(new window.Event('error')); });
    await flush(10);
    eq(q(container, '.vayu-ig').dataset.igMode, 'follow');
    ok(!q(container, '.vayu-ig-img'), 'broken image removed');
    eq(q(container, '.vayu-ig-frame').getAttribute('href'), PROFILE);
    lacks(text(container), 'View post');
  });

  test('Instagram: an invalid date is omitted, a missing caption gets a neutral line', async () => {
    const { container } = await mount(<InstagramShowcase data={{ ...POST, latestPost: { ...POST.latestPost, date: 'not-a-date', caption: '' } }} />);
    ok(!q(container, '.vayu-ig-date'), 'no date row');
    has(text(container), 'The latest from @vayu_gis.');
    eq(q(container, '.vayu-ig-img').getAttribute('alt'), 'Latest Instagram post from @vayu_gis');
  });

  test('Instagram: a long caption is clamped to three lines in the stylesheet', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} />);
    const css = q(container, 'style').textContent;
    has(css, '-webkit-line-clamp: 3'); has(css, 'aspect-ratio: 4 / 5');
  });

  test('Instagram: reduced-motion users get no animation and no entrance clip', async () => {
    const css = q((await mount(<InstagramShowcase data={POST} />)).container, 'style').textContent;
    has(css, '@media (prefers-reduced-motion: reduce)');
    has(css, 'animation: none !important'); has(css, 'clip-path: none !important');
    has(css, '[data-active="false"]');      // infinite animations also pause while the section is off screen
  });

  test('Instagram: the pointer tilts the card (max 3.5deg each way) and releasing resets it; touch and reduced motion do nothing', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} />);
    const stage = q(container, '.vayu-ig-stage');
    stage.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 });
    await act(async () => { stage.dispatchEvent(mouse('pointermove', 100, 0)); await new Promise((r) => setTimeout(r, 10)); });
    eq(stage.style.getPropertyValue('--ig-ry'), '3.50deg', 'right edge tilts +3.5deg'); eq(stage.style.getPropertyValue('--ig-rx'), '3.50deg', 'top edge tilts +3.5deg');
    eq(stage.style.getPropertyValue('--ig-mx'), '100.0%');
    await act(async () => { stage.dispatchEvent(new window.MouseEvent('pointerout', { bubbles: true, relatedTarget: document.body })); });   // React derives onPointerLeave from pointerout, as a browser fires it
    eq(stage.style.getPropertyValue('--ig-ry'), '0deg'); eq(stage.style.getPropertyValue('--ig-rx'), '0deg');
    const touch = mouse('pointermove', 100, 100); Object.defineProperty(touch, 'pointerType', { value: 'touch' });
    stage.style.setProperty('--ig-ry', '0deg');
    await act(async () => { stage.dispatchEvent(touch); await new Promise((r) => setTimeout(r, 10)); });
    eq(stage.style.getPropertyValue('--ig-ry'), '0deg', 'touch is ignored');
  });

  test('Instagram: with prefers-reduced-motion the card never tilts', async () => {
    const prev = window.matchMedia;
    window.matchMedia = (q2) => ({ matches: /reduce/.test(q2), media: q2, addEventListener() {}, removeEventListener() {} });
    try {
      const { container } = await mount(<InstagramShowcase data={POST} />);
      const stage = q(container, '.vayu-ig-stage');
      stage.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 100 });
      await act(async () => { stage.dispatchEvent(mouse('pointermove', 100, 0)); await new Promise((r) => setTimeout(r, 10)); });
      eq(stage.style.getPropertyValue('--ig-ry'), '', 'no tilt variable was set');
    } finally { window.matchMedia = prev; }
  });

  test('Instagram: off-screen the section is inactive, on-screen it enters once and stays entered', async () => {
    const instances = [];
    class FakeIO { constructor(cb, o) { this.cb = cb; this.o = o; instances.push(this); } observe() {} unobserve() {} disconnect() {} }
    const prev = globalThis.IntersectionObserver; globalThis.IntersectionObserver = FakeIO;
    try {
      const { container } = await mount(<InstagramShowcase data={POST} root={null} />);
      const el = q(container, '.vayu-ig');
      eq([el.dataset.entered, el.dataset.active], ['false', 'false']);
      await act(async () => { instances[0].cb([{ isIntersecting: true }]); });
      eq([el.dataset.entered, el.dataset.active], ['true', 'true']);
      await act(async () => { instances[0].cb([{ isIntersecting: false }]); });
      eq([el.dataset.entered, el.dataset.active], ['true', 'false'], 'stays entered, animations pause');
    } finally { globalThis.IntersectionObserver = prev; }
  });

  test('Instagram footer icon: the standard glyph, labelled, opens the profile in a new tab, brand gradient only on the hover layer', async () => {
    const { container } = await mount(<InstagramFooterLink />);
    const a = q(container, 'a.vayu-igf');
    eq(a.getAttribute('href'), PROFILE); eq(a.target, '_blank'); has(a.rel, 'noopener'); has(a.getAttribute('aria-label'), '@vayu_gis'); has(a.getAttribute('aria-label'), 'new tab');
    const svgs = qa(a, 'svg');
    eq(svgs.length, 2, 'rest layer + hover layer');
    ok(svgs.every((s) => qa(s, 'rect').length === 1 && qa(s, 'circle').length === 2), 'standard glyph: rounded square, lens, flash dot');
    eq(qa(q(a, '.vayu-igf-plain'), 'linearGradient').length, 0, 'rest layer is monochrome');
    eq(qa(q(a, '.vayu-igf-brand'), 'linearGradient').length, 1, 'hover layer carries the Instagram gradient');
    const stops = qa(q(a, '.vayu-igf-brand'), 'stop').map((s) => s.getAttribute('stop-color').toLowerCase());
    eq(stops, ['#feda75', '#fa7e1e', '#d62976', '#962fbf', '#4f5bd5']);
    has(q(container, 'style').textContent, ':focus-visible');
  });

  test('Instagram glyph: two instances never share a gradient id', async () => {
    const { container } = await mount(<div><InstagramGlyph brand /><InstagramGlyph brand /></div>);
    const ids = qa(container, 'linearGradient').map((g) => g.id);
    eq(ids.length, 2); ok(ids[0] !== ids[1] && ids.every(Boolean), 'ids are unique');
    ok(qa(container, 'rect').every((r) => /^url\(#ig/.test(r.getAttribute('stroke'))), 'strokes reference their own gradient');
  });

  test('Instagram data file: profile URL is clean and an incomplete or broken post entry is caught', async () => {
    eq(igData.profileUrl, `https://www.instagram.com/${igData.handle}/`);
    lacks(JSON.stringify(igData), 'evlk'); lacks(igData.profileUrl, '?');
    const { url, image, date } = igData.latestPost;
    ok(!!url === !!image, 'url and image must be set together, or both left empty');
    if (url) {
      ok(/^https:\/\/www\.instagram\.com\/(p|reel|tv)\/[A-Za-z0-9_-]+\/?$/.test(url), 'post url looks like an Instagram post/reel link without tracking parameters');
      ok(image.startsWith('/instagram/') && fs.existsSync(path.join(root(), 'public', image)), `image file exists under public${image}`);
    }
    if (date) ok(!Number.isNaN(new Date(date).getTime()), 'date parses');
  });

  test('Landing page wiring: the Instagram section sits between Tiers and Developer, and the footer carries the icon after the tagline', async () => {
    const src = read('src/components/LandingPage.jsx');
    const tiers = src.indexOf('data-section="tiers"'), ig = src.indexOf('data-section="instagram"'), dev = src.indexOf('data-section="founder"'), contact = src.indexOf('data-section="contact"');
    ok(tiers > 0 && ig > tiers && dev > ig && contact > dev, 'order: tiers < instagram < developer < contact');
    ok(src.includes('<InstagramShowcase isMobile={isMobile}'), 'section renders the showcase');
    const footer = src.slice(src.indexOf('{/* Footer */}'));
    ok(footer.indexOf('Geospatial &amp; Business Intelligence') > 0 && footer.indexOf('<InstagramFooterLink />') > footer.indexOf('Geospatial &amp; Business Intelligence'), 'icon follows the tagline in the footer');
    ok(!/sectionRefs\.current\.instagram/.test(src), 'not registered with the nav observer (no nav entry for it)');
  });
}
