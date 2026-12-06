import fs from 'node:fs';
import path from 'node:path';
import { act } from 'react';
import { test, mount, flush, click, text, q, qa, eq, ok, has, lacks } from './harness.jsx';
import InstagramShowcase, { InstagramFooterLink, InstagramGlyph, SocialFooterLinks, socialAccounts, earlierPosts, xFeed } from '../src/components/InstagramShowcase.jsx';
import LandingPage from '../src/components/LandingPage.jsx';
import igData from '../src/data/instagram.json';
import socialJson from '../src/data/social.json';

const PROFILE = 'https://www.instagram.com/vayu_gis/';
const POST = {
  handle: 'vayu_gis', profileUrl: PROFILE,
  latestPost: { url: 'https://www.instagram.com/p/ABC123/', image: '/instagram/latest.jpg', caption: 'Monsoon retreat over the Indo-Gangetic plain: vegetation condition by district, from Sentinel-2.', date: '2026-12-03' },
};
const NONE = { accounts: [] };   // Instagram-only: tests about Instagram's own card mount without the X account in social.json
const X_URL = 'https://x.com/Vayu_GIS';
const XSOC = (extra = {}) => ({ accounts: [{ platform: 'x', handle: 'Vayu_GIS', url: X_URL, latestPost: { sameAsInstagram: true, url: '' }, earlierPosts: [], ...extra }] });
const root = () => process.cwd();
const read = (rel) => fs.readFileSync(path.join(root(), rel), 'utf8');
const mouse = (type, x, y) => new window.MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });

export function register() {
  test('Instagram: the default (no post configured) shows a branded Follow card, never a broken image', async () => {
    // social={{ accounts: [] }}: this test is about Instagram's own links; extra platforms (e.g. X in social.json) legitimately link elsewhere
    const { container } = await mount(<InstagramShowcase data={{ ...POST, latestPost: { url: '', image: '', caption: '', date: '' } }} social={NONE} />);
    eq(q(container, '.vayu-ig').dataset.igMode, 'follow');
    ok(!q(container, '.vayu-ig-img'), 'no photo element');
    ok(q(container, '.vayu-ig-medallion'), 'branded medallion shown instead');
    has(text(container), 'Follow @vayu_gis'); has(text(container), 'What\u2019s new'); lacks(text(container), 'View on Instagram');
    const links = qa(container, 'a');
    ok(links.length >= 2 && links.every((a) => a.getAttribute('href') === PROFILE), 'every link goes to the profile');
    ok(links.every((a) => a.target === '_blank' && /noopener/.test(a.rel) && /noreferrer/.test(a.rel)), 'external links are noopener noreferrer');
  });

  test('Instagram: a configured post shows its image, caption, date and links to the post', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={NONE} />);
    eq(q(container, '.vayu-ig').dataset.igMode, 'post');
    const img = q(container, '.vayu-ig-img');
    eq(img.getAttribute('src'), '/instagram/latest.jpg'); eq(img.getAttribute('width'), '1080'); eq(img.getAttribute('height'), '1350');   // 4:5 portrait, dimensions reserved
    has(img.getAttribute('alt'), 'Monsoon retreat');
    eq(q(container, '.vayu-ig-frame').getAttribute('href'), POST.latestPost.url);
    has(text(container), '2026'); has(text(container), 'Monsoon retreat over the Indo-Gangetic plain'); has(text(container), 'View on Instagram');
    eq(qa(container, 'a').filter((a) => a.textContent.includes('Follow @vayu_gis'))[0].getAttribute('href'), PROFILE, 'Follow still goes to the profile');
    eq(qa(container, 'a').filter((a) => a.getAttribute('aria-label') === 'Follow @vayu_gis on Instagram (opens in a new tab)').length, 1, 'one Follow link, under the card');
  });

  test('Instagram: if the post image fails to load the card falls back to the Follow state and links to the profile', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={NONE} />);
    await act(async () => { q(container, '.vayu-ig-img').dispatchEvent(new window.Event('error')); });
    await flush(10);
    eq(q(container, '.vayu-ig').dataset.igMode, 'follow');
    ok(!q(container, '.vayu-ig-img'), 'broken image removed');
    eq(q(container, '.vayu-ig-frame').getAttribute('href'), PROFILE);
    lacks(text(container), 'View on Instagram');
  });

  test('Instagram: an invalid date is omitted, a missing caption gets a neutral line', async () => {
    const { container } = await mount(<InstagramShowcase data={{ ...POST, latestPost: { ...POST.latestPost, date: 'not-a-date', caption: '' } }} social={NONE} />);
    ok(!q(container, '.vayu-ig-date'), 'no date row');
    has(text(container), 'The latest from @vayu_gis.');
    eq(q(container, '.vayu-ig-img').getAttribute('alt'), 'Latest Instagram post from @vayu_gis');
  });

  test('Instagram: a long caption is clamped to three lines in the stylesheet', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={NONE} />);
    const css = q(container, 'style').textContent;
    has(css, '-webkit-line-clamp: 3'); has(css, 'aspect-ratio: 4 / 5');
  });

  test('Instagram: reduced-motion users get no animation and no entrance clip', async () => {
    const css = q((await mount(<InstagramShowcase data={POST} social={NONE} />)).container, 'style').textContent;
    has(css, '@media (prefers-reduced-motion: reduce)');
    has(css, 'animation: none !important'); has(css, 'clip-path: none !important');
    has(css, '[data-active="false"]');      // infinite animations also pause while the section is off screen
  });

  test('Instagram: the pointer tilts the card (max 3.5deg each way) and releasing resets it; touch and reduced motion do nothing', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={NONE} />);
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
      const { container } = await mount(<InstagramShowcase data={POST} social={NONE} />);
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
      const { container } = await mount(<InstagramShowcase data={POST} root={null} social={NONE} />);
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
    const seen = new Set([url]);
    for (const p of igData.earlierPosts || []) {
      ok(/^https:\/\/www\.instagram\.com\/(p|reel|tv)\/[A-Za-z0-9_-]+\/?$/.test(p.url), `earlier post url is clean: ${p.url}`);
      ok(!seen.has(p.url), `an earlier post is listed once and is not the featured post: ${p.url}`); seen.add(p.url);
      if (p.image) ok(p.image.startsWith('/instagram/') && fs.existsSync(path.join(root(), 'public', p.image)), `earlier post image exists: ${p.image}`);
      if (p.date) ok(!Number.isNaN(new Date(p.date).getTime()), 'earlier post date parses');
    }
    eq(socialAccounts(socialJson).length, (socialJson.accounts || []).length, 'every entry in social.json is valid (https url, not instagram, no duplicates)');
    const rawX = (socialJson.accounts || []).find((a) => a.platform === 'x' || a.platform === 'twitter');
    if (rawX) {
      const lp = rawX.latestPost || {}, feed = xFeed(socialJson, igData);
      ok(!lp.url || /^https:\/\/(x|twitter)\.com\/[A-Za-z0-9_]{1,15}\/status\/\d+\/?$/.test(lp.url), 'X latest post url is a status link, or empty until it is posted');
      ok(!lp.sameAsInstagram || (igData.latestPost.image && feed.latest.image), 'sameAsInstagram needs an Instagram post to copy from');
      if (feed.latest.image) ok(fs.existsSync(path.join(root(), 'public', feed.latest.image)), `X latest image exists: ${feed.latest.image}`);
      const rawEarlier = rawX.earlierPosts || [];
      eq(feed.earlier.length, Math.min(rawEarlier.length, 2), 'every X earlier post that can be shown is valid (status url, local image if any); none is silently dropped');
      eq(new Set(rawEarlier.map((p) => p.url)).size, rawEarlier.length, 'no X post is listed twice');
      for (const p of feed.earlier) if (p.image) ok(fs.existsSync(path.join(root(), 'public', p.image)), `X earlier image exists: ${p.image}`);
    }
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

  test('Social layout: X card | X earlier | heading | Instagram earlier | Instagram card, mirrored; without an X account it is Instagram only', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={XSOC()} />);
    eq(qa(container, '.vayu-ig').map((c) => c.dataset.platform), ['x', 'instagram']);
    eq(qa(container, '.vayu-pile').map((p) => [p.dataset.platform, p.dataset.side]), [['x', 'left'], ['instagram', 'right']]);
    eq(qa(container, '.vayu-col').map((c) => c.className.replace('vayu-col ', '')), ['vayu-a-xcard', 'vayu-a-xpile', 'vayu-a-icard', 'vayu-a-ipile']);
    eq(q(container, '.vayu-social-grid').dataset.x, 'true');
    const css = q(container, 'style').textContent;
    has(css, 'grid-template-areas: "xhead xhead head ihead ihead" "xcard xpile head ipile icard"');
    has(css, '.vayu-pile[data-side="left"] .vayu-pile-list li + li { margin-left: -32%; }'); has(css, '.vayu-pile[data-side="right"] .vayu-pile-list li + li { margin-right: -32%; }');   // mirrored cascade
    has(css, '@media (max-width: 1040px)'); has(css, '@media (max-width: 640px)');   // folds to two columns, then one
    const ig = await mount(<InstagramShowcase data={POST} social={NONE} />);
    eq(qa(ig.container, '.vayu-ig').map((c) => c.dataset.platform), ['instagram']); eq(q(ig.container, '.vayu-social-grid').dataset.x, 'false');
    has(q(ig.container, 'style').textContent, 'grid-template-areas: "head ihead ihead" "head ipile icard"');
  });

  test('Social X card: shows the same image and caption as Instagram, links to the profile until the status URL is set, then to the post', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={XSOC()} />);
    const card = q(container, '.vayu-ig[data-platform="x"]');
    eq(card.dataset.igMode, 'post');
    eq(q(card, '.vayu-ig-img').getAttribute('src'), POST.latestPost.image); has(text(card), 'Monsoon retreat over the Indo-Gangetic plain'); has(text(card), '2026');
    has(text(card), '@Vayu_GIS'); has(text(card), 'View on X'); lacks(text(card), 'Instagram');
    eq(q(card, '.vayu-ig-frame').getAttribute('href'), X_URL); eq(q(card, '.vayu-ig-frame').getAttribute('aria-label'), 'Open @Vayu_GIS on X (opens in a new tab)');
    eq(q(card, 'a.vayu-ig-follow').getAttribute('href'), X_URL); has(text(q(card, 'a.vayu-ig-follow')), 'Follow @Vayu_GIS');
    const STATUS = 'https://x.com/Vayu_GIS/status/1865000000000000000';
    const withUrl = await mount(<InstagramShowcase data={POST} social={XSOC({ latestPost: { sameAsInstagram: true, url: STATUS } })} />);
    const c2 = q(withUrl.container, '.vayu-ig[data-platform="x"] .vayu-ig-frame');
    eq(c2.getAttribute('href'), STATUS); has(c2.getAttribute('aria-label'), 'latest X post');
    eq(q(withUrl.container, '.vayu-ig[data-platform="x"] a.vayu-ig-follow').getAttribute('href'), X_URL, 'Follow always goes to the profile, even when the card links to a post');
    for (const bad of ['http://x.com/Vayu_GIS/status/1', 'https://x.com/Vayu_GIS', 'https://evil.example/Vayu_GIS/status/1', 'javascript:alert(1)']) {
      const m = await mount(<InstagramShowcase data={POST} social={XSOC({ latestPost: { sameAsInstagram: true, url: bad } })} />);
      eq(q(m.container, '.vayu-ig[data-platform="x"] .vayu-ig-frame').getAttribute('href'), X_URL, `invalid status url falls back to the profile: ${bad}`);
    }
    // own image: local paths only; without any image the card is the branded Follow card
    const own = await mount(<InstagramShowcase data={POST} social={XSOC({ latestPost: { url: '', image: '/instagram/x-only.jpg', caption: 'Only on X' } })} />);
    eq(q(own.container, '.vayu-ig[data-platform="x"] .vayu-ig-img').getAttribute('src'), '/instagram/x-only.jpg'); has(text(q(own.container, '.vayu-ig[data-platform="x"]')), 'Only on X');
    for (const lp of [{ image: 'https://evil.example/x.jpg', caption: 'c' }, { image: '//evil.example/x.jpg', caption: 'c' }, {}]) {
      const m = await mount(<InstagramShowcase data={POST} social={XSOC({ latestPost: lp })} />);
      eq(q(m.container, '.vayu-ig[data-platform="x"]').dataset.igMode, 'follow', `no usable local image: ${JSON.stringify(lp)}`);
    }
    const none = await mount(<InstagramShowcase data={{ ...POST, latestPost: { url: '', image: '', caption: '', date: '' } }} social={XSOC()} />);
    eq(q(none.container, '.vayu-ig[data-platform="x"]').dataset.igMode, 'follow', 'sameAsInstagram with no Instagram post: nothing to copy');
  });

  test('Social X feed: earlier X posts need a status URL (an image is optional but must be local); the featured post is dropped and only the newest two are kept; the handle falls back to the URL', async () => {
    const mk = (id, extra = {}) => ({ url: `https://x.com/Vayu_GIS/status/${id}`, image: '/instagram/e.jpg', caption: `Post ${id}`, date: '2026-12-01', ...extra });
    const feed = xFeed(XSOC({ latestPost: { sameAsInstagram: true, url: 'https://x.com/Vayu_GIS/status/9' }, earlierPosts: [
      mk(3, { url: 'https://x.com/Vayu_GIS' }), mk(4, { image: 'https://evil.example/e.jpg' }), mk(5, { url: 'https://x.com/Vayu_GIS/status/9' }),
      mk(1), mk(2, { url: 'https://twitter.com/Vayu_GIS/status/2', image: undefined }), mk(6)] }), POST);
    eq(feed.earlier.map((p) => p.caption), ['Post 1', 'Post 2'], 'bad url, remote image and the featured post are dropped; image-less posts stay; capped at two');
    eq(xFeed(NONE, POST), null, 'no X account, no X side');
    eq(xFeed({ accounts: [{ platform: 'twitter', url: 'https://x.com/SomeOne' }] }, POST).handle, 'SomeOne');
    eq(xFeed(XSOC(), POST).latest.caption, POST.latestPost.caption, 'sameAsInstagram copies the caption');
    const { container } = await mount(<InstagramShowcase data={POST} social={XSOC({ earlierPosts: [{ url: 'https://x.com/Vayu_GIS/status/2' }, { url: 'https://x.com/Vayu_GIS/status/1' }] })} />);
    eq(qa(q(container, '.vayu-pile[data-platform="x"]'), 'a.vayu-pile-card').map((a) => a.getAttribute('href')), ['https://x.com/Vayu_GIS/status/2', 'https://x.com/Vayu_GIS/status/1']);
  });

  test('Social: only the newest two previous posts are real, linked cards; older ones stay in the file; malformed ones and the featured post are skipped', async () => {
    const mk = (code, extra = {}) => ({ url: `https://www.instagram.com/p/${code}/`, image: '/instagram/x.jpg', caption: `TITLE ${code}\n\nBody for ${code}.\n\n#tag`, date: '2026-11-20', ...extra });
    const data = { ...POST, earlierPosts: [{ ...mk('CCC'), url: 'http://www.instagram.com/p/CCC/' }, mk('DDD', { url: POST.latestPost.url }), mk('AAA'), mk('BBB', { caption: 'TITLE BBB\n#only #hashtags' }), mk('EEE'), mk('FFF')] };
    eq(earlierPosts(data).map((p) => p.url.split('/')[4]), ['AAA', 'BBB'], 'http and featured-duplicate skipped, then the newest two');
    eq(earlierPosts(data, 4).map((p) => p.url.split('/')[4]), ['AAA', 'BBB', 'EEE', 'FFF'], 'the limit is a parameter; the rest of the list is kept, not discarded');
    const { container } = await mount(<InstagramShowcase data={data} social={NONE} />);
    const cards = qa(container, 'a.vayu-pile-card');
    eq(cards.map((c) => c.getAttribute('href')), ['AAA', 'BBB'].map((c) => `https://www.instagram.com/p/${c}/`));
    ok(cards.every((r) => r.target === '_blank' && /noopener/.test(r.rel) && /noreferrer/.test(r.rel)), 'external, noopener noreferrer');
    has(cards[0].getAttribute('aria-label'), 'TITLE AAA'); has(cards[0].getAttribute('aria-label'), '2026'); eq(cards[0].title, 'TITLE AAA');
    has(cards[1].getAttribute('aria-label'), 'TITLE BBB');
    eq(q(cards[0], 'img.vayu-pile-thumb').getAttribute('alt'), '', 'thumbnails are decorative; the link carries the accessible name');
    eq(qa(container, '.vayu-pile-list > li').map((li) => li.style.zIndex), ['3', '2', '1'], 'newest on top, nearest the card');
    has(text(container), 'Previous posts');
  });

  test('Social piles: a post without an image (or whose image fails) shows a branded tile that is still a link; the faint slots behind are decoration only', async () => {
    const data = { ...POST, earlierPosts: [
      { url: 'https://www.instagram.com/reel/RRR/' }, { url: 'https://www.instagram.com/p/PPP/', image: '/instagram/b.jpg', caption: 'Has a picture' }] };
    const { container } = await mount(<InstagramShowcase data={data} social={NONE} />);
    let cards = qa(container, 'a.vayu-pile-card');
    eq(cards.length, 2); ok(q(cards[0], '.vayu-pile-tile') && !q(cards[0], 'img.vayu-pile-thumb'), 'no image: tile');
    has(text(cards[0]), 'Reel'); has(cards[0].getAttribute('aria-label'), 'Instagram reel');
    ok(q(cards[1], 'img.vayu-pile-thumb') && !q(cards[1], '.vayu-pile-tile'), 'image: thumbnail');
    const slots = qa(container, 'li.vayu-pile-slot');
    eq(slots.length, 1, 'padded to three cards'); ok(slots.every((li) => li.getAttribute('aria-hidden') === 'true' && !q(li, 'a') && !q(li, 'button')), 'slots are not links and are hidden from assistive tech');
    await act(async () => { q(cards[1], 'img.vayu-pile-thumb').dispatchEvent(new window.Event('error')); });
    cards = qa(container, 'a.vayu-pile-card');
    eq(cards.length, 2, 'a broken image does not remove the link'); ok(q(cards[1], '.vayu-pile-tile'), 'it falls back to the tile'); eq(cards[1].getAttribute('href'), 'https://www.instagram.com/p/PPP/');
    const none = await mount(<InstagramShowcase data={POST} social={NONE} />);
    eq(qa(none.container, 'a.vayu-pile-card').length, 0); eq(qa(none.container, 'li.vayu-pile-slot').length, 3, 'an empty pile is three faint slots');
    lacks(text(none.container), 'More soon');
    const xt = await mount(<InstagramShowcase data={POST} social={XSOC({ earlierPosts: [{ url: 'https://x.com/Vayu_GIS/status/7' }] })} />);
    has(text(q(xt.container, '.vayu-pile[data-platform="x"] a.vayu-pile-card')), 'Post'); has(q(xt.container, '.vayu-pile[data-platform="x"] a.vayu-pile-card').getAttribute('aria-label'), 'X post');
  });

  test('Social halves are titled Twitter and Instagram (with their handles) and look different: X is squared with brackets, dot grid and scan line; Instagram is rounder with bokeh and a sheen', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={XSOC()} />);
    eq(qa(container, 'h3.vayu-phead').map((h) => [h.dataset.platform, h.dataset.side, text(q(h, '.vayu-phead-name')), text(q(h, '.vayu-phead-handle'))]), [['x', 'left', 'Twitter', '@Vayu_GIS'], ['instagram', 'right', 'Instagram', '@vayu_gis']]);
    ok(q(container, 'h2').compareDocumentPosition(q(container, 'h3')) & 4, 'the main heading comes before the half titles in reading order');
    const x = q(container, '.vayu-ig[data-platform="x"]'), ig = q(container, '.vayu-ig[data-platform="instagram"]');
    ok(q(x, '.vayu-ig-scan') && q(x, '.vayu-ig-dots') && qa(x, '.vayu-ig-corner').length === 4, 'X: scan line, dot grid, four corner brackets');
    ok(!q(x, '.vayu-ig-sheen') && !q(x, '.vayu-ig-bokeh'), 'X has no sheen or bokeh');
    ok(q(ig, '.vayu-ig-sheen') && qa(ig, '.vayu-ig-bokeh i').length === 3, 'Instagram: sheen and three bokeh orbs');
    ok(!q(ig, '.vayu-ig-scan') && !q(ig, '.vayu-ig-dots') && qa(ig, '.vayu-ig-corner').length === 0, 'Instagram has no scan line, dot grid or brackets');
    const css = q(container, 'style').textContent;
    has(css, '[data-platform="x"] { --pa: #6fb3d8'); has(css, '[data-platform="instagram"] { --pa: #e8895e');   // different accent sets
    has(css, '.vayu-ig[data-platform="x"] .vayu-ig-ring { animation-duration: 17s; animation-direction: reverse; }');   // ring turns the other way
    has(css, '.vayu-ig[data-platform="x"] .vayu-ig-frame { border-radius: 14px; }'); has(css, '.vayu-ig[data-platform="instagram"] .vayu-ig-frame { border-radius: 28px; }');
    const ig2 = await mount(<InstagramShowcase data={POST} social={NONE} />);
    eq(qa(ig2.container, 'h3.vayu-phead').length, 1, 'Instagram-only: one half title');
  });

  test('Social heading: "What\u2019s new" over a living haze (five noise layers with unique filter ids, hidden from assistive tech), paused off screen and under reduced motion', async () => {
    const m = await mount(<div><InstagramShowcase data={POST} social={NONE} /><InstagramShowcase data={POST} social={NONE} /></div>);
    eq(text(qa(m.container, 'h2')[0]), 'What\u2019s new'); eq(qa(m.container, 'h2')[0].id, 'vayu-ig-title');
    const cloud = qa(m.container, '.vayu-cloud')[0];
    eq(cloud.getAttribute('aria-hidden'), 'true'); eq(qa(cloud, '.vayu-cloud-layer').length, 5); eq(qa(cloud, 'feTurbulence').length, 5);
    eq(new Set(qa(cloud, 'feTurbulence').map((f) => f.getAttribute('seed'))).size, 5, 'every layer has its own noise');
    const ids = qa(m.container, 'filter').map((f) => f.id);
    eq(ids.length, 10); ok(new Set(ids).size === 10 && ids.every(Boolean), 'two instances never share a filter id');
    ok(qa(m.container, 'rect[filter]').every((r) => ids.includes(r.getAttribute('filter').replace(/^url\(#|\)$/g, ''))), 'every layer references its own filter');
    const css = q(m.container, 'style').textContent;
    has(css, '.vayu-social[data-inview="false"] .vayu-cloud-layer, .vayu-social[data-inview="false"] .vayu-cloud-glow { animation-play-state: paused; }');
    has(css, '.vayu-social *, .vayu-social *::before { animation: none !important; transition: none !important; }');
    has(css, '.vayu-social .vayu-cloud-par { transform: none !important; }');
    ok(/animation: vayu-cloud-a [^;]*infinite alternate, vayu-cloud-fadeA/.test(css) && /animation: vayu-cloud-b [^;]*vayu-cloud-fadeB/.test(css), 'the two gold layers cross-fade in opposite phase while drifting');
    ok(/vayu-cloud-layer \{[^}]*mask-image: radial-gradient/.test(css), 'each layer fades to nothing at its own edge, so no box edges show');
  });

  test('Social haze leans towards the pointer (mouse only) and settles back; touch and reduced motion do nothing', async () => {
    const { container } = await mount(<InstagramShowcase data={POST} social={NONE} />);
    const sec = q(container, '.vayu-social'), cloud = q(container, '.vayu-cloud');
    sec.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100, right: 200, bottom: 100 });
    await act(async () => { sec.dispatchEvent(mouse('pointermove', 200, 0)); await new Promise((r) => setTimeout(r, 15)); });
    eq([cloud.style.getPropertyValue('--cx'), cloud.style.getPropertyValue('--cy')], ['1.000', '-1.000'], 'right-top corner leans +1, -1');
    await act(async () => { sec.dispatchEvent(mouse('pointermove', 100, 50)); await new Promise((r) => setTimeout(r, 15)); });
    eq([cloud.style.getPropertyValue('--cx'), cloud.style.getPropertyValue('--cy')], ['0.000', '0.000']);
    await act(async () => { sec.dispatchEvent(mouse('pointermove', 400, 400)); await new Promise((r) => setTimeout(r, 15)); });
    eq(cloud.style.getPropertyValue('--cx'), '1.000', 'clamped to the range');
    await act(async () => { sec.dispatchEvent(new window.MouseEvent('pointerout', { bubbles: true, relatedTarget: document.body })); });
    eq([cloud.style.getPropertyValue('--cx'), cloud.style.getPropertyValue('--cy')], ['0', '0'], 'leaving settles it back');
    const touch = mouse('pointermove', 0, 0); Object.defineProperty(touch, 'pointerType', { value: 'touch' });
    await act(async () => { sec.dispatchEvent(touch); await new Promise((r) => setTimeout(r, 15)); });
    eq(cloud.style.getPropertyValue('--cx'), '0', 'touch is ignored');
    const prev = window.matchMedia; window.matchMedia = (q2) => ({ matches: /reduce/.test(q2), media: q2, addEventListener() {}, removeEventListener() {} });
    try {
      const m = await mount(<InstagramShowcase data={POST} social={NONE} />);
      const s2 = q(m.container, '.vayu-social'), c2 = q(m.container, '.vayu-cloud');
      s2.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100 });
      await act(async () => { s2.dispatchEvent(mouse('pointermove', 200, 0)); await new Promise((r) => setTimeout(r, 15)); });
      eq(c2.style.getPropertyValue('--cx'), '', 'reduced motion: the haze never moves');
    } finally { window.matchMedia = prev; }
  });

  test('Social: the section tracks whether it is on screen so the haze pauses while it is off screen', async () => {
    const instances = [];
    class FakeIO { constructor(cb) { this.cb = cb; instances.push(this); } observe(el) { this.el = el; } unobserve() {} disconnect() {} }
    const prev = globalThis.IntersectionObserver; globalThis.IntersectionObserver = FakeIO;
    try {
      const { container } = await mount(<InstagramShowcase data={POST} social={XSOC()} />);
      const sec = q(container, '.vayu-social'); const io = instances.find((i) => i.el === sec);
      ok(io, 'the section itself is observed');
      eq(sec.dataset.inview, 'true');
      await act(async () => { io.cb([{ isIntersecting: false }]); }); eq(sec.dataset.inview, 'false');
      await act(async () => { io.cb([{ isIntersecting: true }]); }); eq(sec.dataset.inview, 'true');
      eq(instances.filter((i) => i.el && i.el.classList.contains('vayu-ig-stage')).length, 2, 'each card has its own observer');
    } finally { globalThis.IntersectionObserver = prev; }
  });

  test('Social accounts: plug-and-play entries are validated (https only, no instagram, no duplicates), "twitter" maps to X, unknown platforms still render; X is a card, not a chip', async () => {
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

    const social = { accounts: [{ platform: 'twitter', handle: 'vayu_gis', url: 'https://x.com/vayu_gis' }, { platform: 'linkedin', handle: 'vayu', url: 'https://www.linkedin.com/company/vayu' }, { platform: 'mastodon', url: 'https://example.social/@vayu' }] };
    const { container } = await mount(<InstagramShowcase data={POST} social={social} />);
    const chips = qa(container, 'a.vayu-ig-chip');
    eq(chips.map((c) => c.getAttribute('href')), ['https://www.linkedin.com/company/vayu', 'https://example.social/@vayu'], 'X has its own card, so it is not repeated as a chip');
    has(text(chips[0]), 'LinkedIn'); has(text(chips[0]), '@vayu'); has(text(chips[1]), 'Mastodon');
    ok(chips.every((c) => c.target === '_blank' && /noopener/.test(c.rel)), 'external, noopener');
    has(chips[0].getAttribute('aria-label'), 'new tab'); eq(qa(chips[0], 'svg path')[0].getAttribute('d').slice(0, 6), 'M10 14', 'generic link glyph, not the X mark');
    has(text(container), 'Also find us on');
    eq(qa(container, '.vayu-ig').length, 2, 'X card and Instagram card');
    const none = await mount(<InstagramShowcase data={POST} social={XSOC()} />);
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
