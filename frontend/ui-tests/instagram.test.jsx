import fs from 'node:fs';
import path from 'node:path';
import { act } from 'react';
import { test, mount, flush, click, text, q, qa, eq, ok, has, lacks } from './harness.jsx';
import InstagramShowcase, { InstagramFooterLink, InstagramGlyph, SocialFooterLinks, socialAccounts, earlierPosts } from '../src/components/InstagramShowcase.jsx';
import LandingPage from '../src/components/LandingPage.jsx';
import igData from '../src/data/instagram.json';
import socialJson from '../src/data/social.json';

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
    // social={{ accounts: [] }}: this test is about Instagram's own links; extra platforms (e.g. X in social.json) legitimately link elsewhere
    const { container } = await mount(<InstagramShowcase data={{ ...POST, latestPost: { url: '', image: '', caption: '', date: '' } }} social={{ accounts: [] }} />);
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
    for (const p of igData.earlierPosts || []) {
      ok(/^https:\/\/www\.instagram\.com\/(p|reel|tv)\/[A-Za-z0-9_-]+\/?$/.test(p.url), `earlier post url is clean: ${p.url}`);
      ok(p.image.startsWith('/instagram/') && fs.existsSync(path.join(root(), 'public', p.image)), `earlier post image exists: ${p.image}`);
      if (p.date) ok(!Number.isNaN(new Date(p.date).getTime()), 'earlier post date parses');
      ok(p.url !== url, 'an earlier post is not also the featured post');
    }
    eq(socialAccounts(socialJson).length, (socialJson.accounts || []).length, 'every entry in social.json is valid (https url, not instagram, no duplicates)');
  });

  test('Landing page wiring: a Social nav entry, the section sits between Tiers and Developer, and the footer carries the social icons after the tagline', async () => {
    const src = read('src/components/LandingPage.jsx');
    const tiers = src.indexOf('data-section="tiers"'), soc = src.indexOf('data-section="social"'), dev = src.indexOf('data-section="founder"'), contact = src.indexOf('data-section="contact"');
    ok(tiers > 0 && soc > tiers && dev > soc && contact > dev, 'order: tiers < social < developer < contact');
    ok(src.includes('<InstagramShowcase isMobile={isMobile}'), 'section renders the showcase');
    ok(/\['tiers', 'Tiers'\], \['social', 'Social'\], \['founder', 'Developer'\]/.test(src), 'nav entry sits between Tiers and Developer');
    ok(/sectionRefs\.current\.social = el/.test(src), 'registered with the nav observer so the link highlights');
    const footer = src.slice(src.indexOf('{/* Footer */}'));
    ok(footer.indexOf('Geospatial &amp; Business Intelligence') > 0 && footer.indexOf('<SocialFooterLinks />') > footer.indexOf('Geospatial &amp; Business Intelligence'), 'icons follow the tagline in the footer');
  });

  test('Social nav: the real page has a Social button that scrolls to the Social section', async () => {
    class NoopIO { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } }
    const prevIO = globalThis.IntersectionObserver; globalThis.IntersectionObserver = NoopIO;
    const scrolled = [];
    const { container, unmount } = await mount(<LandingPage apiUrl="http://x" onSelectTier={() => {}} />);
    try {
      qa(container, '[data-section]').forEach((el) => { el.scrollIntoView = function () { scrolled.push(this.dataset.section); }; });
      const labels = qa(container, 'button.vayu-nav-btn').map((b) => b.textContent.trim());
      eq(labels, ['Home', 'About', 'Tiers', 'Social', 'Developer', 'Contact']);
      await click(qa(container, 'button.vayu-nav-btn').find((b) => b.textContent.trim() === 'Social'));
      eq(scrolled, ['social']);
      ok(q(container, '[data-section="social"] .vayu-ig'), 'the section holds the showcase');
    } finally { await unmount(); globalThis.IntersectionObserver = prevIO; }
  });

  test('Nav highlight follows scroll position: Social wins while it is at the top even though the short Developer section below is mostly on screen; the last section wins at the bottom', async () => {
    class NoopIO { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } }
    const prevIO = globalThis.IntersectionObserver; globalThis.IntersectionObserver = NoopIO;
    const { container, unmount } = await mount(<LandingPage apiUrl="http://x" onSelectTier={() => {}} />);
    try {
      const scroller = qa(container, 'div').find((d) => d.style.overflowY === 'auto');
      ok(scroller, 'found the scroll container');
      const def = (el, k, v) => Object.defineProperty(el, k, { configurable: true, value: v });
      scroller.getBoundingClientRect = () => ({ top: 0, bottom: 900, left: 0, right: 1366, width: 1366, height: 900 });
      def(scroller, 'clientHeight', 900); def(scroller, 'scrollHeight', 6000);
      const sections = Object.fromEntries(qa(container, '[data-section]').map((el) => [el.dataset.section, el]));
      const layout = (tops, scrollTop) => {
        for (const [id, top] of Object.entries(tops)) sections[id].getBoundingClientRect = () => ({ top, bottom: top + 600, left: 0, right: 1366, width: 1366, height: 600 });
        def(scroller, 'scrollTop', scrollTop);
      };
      const active = async () => {
        await act(async () => { scroller.dispatchEvent(new window.Event('scroll')); });
        await flush(60);
        return qa(container, 'button.vayu-nav-btn').filter((b) => b.style.color === 'rgb(201, 168, 106)').map((b) => b.textContent.trim());
      };
      // Social scrolled to the top; Developer begins at 676 of 900 (48% of it visible: the old observer picked Developer here).
      layout({ home: -2800, about: -2100, tiers: -1400, social: 0, founder: 676, contact: 1300 }, 2800);
      eq(await active(), ['Social']);
      layout({ home: -3500, about: -2800, tiers: -2100, social: -676, founder: 0, contact: 624 }, 3476);
      eq(await active(), ['Developer']);
      layout({ home: 0, about: 900, tiers: 1600, social: 2300, founder: 3000, contact: 3600 }, 0);
      eq(await active(), ['Home']);
      // Bottom of the page: Contact is shorter than the viewport so its top never passes the line, but it must still win.
      layout({ home: -5000, about: -4300, tiers: -3600, social: -2900, founder: -2200, contact: 500 }, 5100);
      eq(await active(), ['Contact']);
    } finally { await unmount(); globalThis.IntersectionObserver = prevIO; }
  });

  test('Social: earlier posts are listed under the buttons with title, date and link; malformed ones, the featured post and extras beyond three are dropped', async () => {
    const mk = (code, extra = {}) => ({ url: `https://www.instagram.com/p/${code}/`, image: '/instagram/x.jpg', caption: `TITLE ${code}\n\nBody for ${code}.\n\n#tag`, date: '2026-11-20', ...extra });
    const data = { ...POST, earlierPosts: [mk('AAA'), mk('BBB', { caption: 'TITLE BBB\n#only #hashtags #follow' }), { ...mk('CCC'), url: 'http://www.instagram.com/p/CCC/' }, mk('DDD', { url: POST.latestPost.url }), mk('EEE'), mk('FFF')] };
    eq(earlierPosts(data).map((p) => p.url.split('/')[4]), ['AAA', 'BBB', 'EEE'], 'http, featured-duplicate and the fourth valid are dropped');
    const { container } = await mount(<InstagramShowcase data={data} />);
    const rows = qa(container, 'a.vayu-ig-row');
    eq(rows.length, 3);
    eq(rows.map((r) => r.getAttribute('href')), ['https://www.instagram.com/p/AAA/', 'https://www.instagram.com/p/BBB/', 'https://www.instagram.com/p/EEE/']);
    ok(rows.every((r) => r.target === '_blank' && /noopener/.test(r.rel) && /noreferrer/.test(r.rel)), 'external, noopener noreferrer');
    has(text(rows[0]), 'TITLE AAA'); has(text(rows[0]), 'Body for AAA.'); lacks(text(rows[0]), '#tag'); has(text(rows[0]), '2026');
    lacks(text(rows[1]), '#'); has(text(rows[1]), 'TITLE BBB');
    has(rows[0].getAttribute('aria-label'), 'TITLE AAA'); eq(q(rows[0], 'img').getAttribute('alt'), '', 'thumbnail is decorative; the row has the accessible name');
    has(text(container), 'Earlier posts');
  });

  test('Social: no earlier posts means no "Earlier posts" block; a thumbnail that fails to load removes only its own row', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} />);
    lacks(text(container), 'Earlier posts'); eq(qa(container, 'a.vayu-ig-row').length, 0);
    const two = { ...POST, earlierPosts: [
      { url: 'https://www.instagram.com/p/AAA/', image: '/instagram/a.jpg', caption: 'A', date: '' },
      { url: 'https://www.instagram.com/p/BBB/', image: '/instagram/b.jpg', caption: 'B', date: '' }] };
    const m = await mount(<InstagramShowcase data={two} />);
    eq(qa(m.container, 'a.vayu-ig-row').length, 2);
    await act(async () => { q(qa(m.container, 'a.vayu-ig-row')[0], 'img').dispatchEvent(new window.Event('error')); });
    eq(qa(m.container, 'a.vayu-ig-row').map((r) => r.getAttribute('href')), ['https://www.instagram.com/p/BBB/']);
    const m2 = await mount(<InstagramShowcase data={{ ...two, earlierPosts: [two.earlierPosts[0]] }} />);
    await act(async () => { q(m2.container, 'a.vayu-ig-row img').dispatchEvent(new window.Event('error')); });
    lacks(text(m2.container), 'Earlier posts');
  });

  test('Social accounts: plug-and-play entries are validated (https only, no instagram, no duplicates), "twitter" maps to X, unknown platforms still render', async () => {
    const accounts = socialAccounts({ accounts: [
      { platform: 'twitter', handle: '@vayu_gis', url: 'https://x.com/vayu_gis' },
      { platform: 'x', handle: 'dup', url: 'https://x.com/vayu_gis' },
      { platform: 'linkedin', url: 'http://linkedin.com/company/vayu' },
      { platform: 'github', handle: 'x', url: 'javascript:alert(1)' },
      { platform: 'instagram', handle: 'other', url: 'https://www.instagram.com/other/' },
      { platform: 'mastodon', handle: 'vayu', url: 'https://example.social/@vayu' },
      { platform: '', url: 'https://example.com/' }, null,
    ] });
    eq(accounts.map((a) => [a.platform, a.label, a.handle]), [['x', 'X', 'vayu_gis'], ['mastodon', 'Mastodon', 'vayu']]);
    eq(socialAccounts({}), []); eq(socialAccounts(undefined).length, socialJson.accounts.length);

    const social = { accounts: [{ platform: 'twitter', handle: 'vayu_gis', url: 'https://x.com/vayu_gis' }, { platform: 'mastodon', url: 'https://example.social/@vayu' }] };
    const { container } = await mount(<InstagramShowcase data={POST} social={social} />);
    const chips = qa(container, 'a.vayu-ig-chip');
    eq(chips.map((c) => c.getAttribute('href')), ['https://x.com/vayu_gis', 'https://example.social/@vayu']);
    has(text(chips[0]), 'X'); has(text(chips[0]), '@vayu_gis'); has(text(chips[1]), 'Mastodon');
    ok(chips.every((c) => c.target === '_blank' && /noopener/.test(c.rel)), 'external, noopener');
    has(chips[0].getAttribute('aria-label'), 'new tab'); eq(qa(chips[0], 'svg path').length, 1, 'X glyph is a single path');
    has(text(container), 'Also find us on');
    const none = await mount(<InstagramShowcase data={POST} social={{ accounts: [] }} />);
    lacks(text(none.container), 'Also find us on'); eq(qa(none.container, 'a.vayu-ig-chip').length, 0);
  });

  test('Social footer: Instagram icon first, then one labelled circle per extra account; the extra glyph has no hover layer that could hide it', async () => {
    const { container } = await mount(<SocialFooterLinks social={{ accounts: [{ platform: 'x', handle: 'vayu_gis', url: 'https://x.com/vayu_gis' }] }} />);
    const links = qa(container, 'a.vayu-igf');
    eq(links.map((a) => a.getAttribute('href')), [PROFILE, 'https://x.com/vayu_gis']);
    ok(links.every((a) => a.target === '_blank' && /noopener/.test(a.rel)), 'noopener on all');
    has(links[1].getAttribute('aria-label'), 'X @vayu_gis'); has(links[1].getAttribute('aria-label'), 'new tab');
    eq(qa(links[1], '.vayu-igf-plain').length, 0, 'no .vayu-igf-plain (that class fades out on hover)');
    eq(qa((await mount(<SocialFooterLinks social={{ accounts: [] }} />)).container, 'a.vayu-igf').length, 1, 'with no extra accounts the footer is unchanged: one Instagram icon');
  });
}
