import { test, mount, click, text, q, qa, eq, ok, has } from './harness.jsx';
import LandingPage from '../src/components/LandingPage.jsx';

// WCAG relative luminance / contrast, so the test can fail if an accent is
// ever changed to something unreadable on the card background (#161f33).
const lum = (hex) => {
  const h = hex.replace('#', '');
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
const CARD_BG = '#161f33';
const hexToRgb = (hex) => { const h = hex.replace('#', ''); return `rgb(${parseInt(h.slice(0, 2), 16)}, ${parseInt(h.slice(2, 4), 16)}, ${parseInt(h.slice(4, 6), 16)})`; };

export function register() {
  test('Landing tier cards: each tier has its own accent, readable on the card, and Enter still picks that tier', async () => {
    const picked = [];
    class NoopIO { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } }
    const prevIO = globalThis.IntersectionObserver; globalThis.IntersectionObserver = NoopIO;
    const { container, unmount } = await mount(<LandingPage apiUrl="http://x" onSelectTier={(id) => picked.push(id)} />);
    try {
    const cards = qa(container, '.vayu-tier-card');
    eq(cards.map((c) => c.dataset.tier), ['business', 'agri', 'remote_sensing', 'full']);

    const main = (c) => c.style.getPropertyValue('--tier-main');
    const second = (c) => c.style.getPropertyValue('--tier-second');
    const mains = cards.map(main);
    ok(mains.every((m) => /^#[0-9a-f]{6}$/i.test(m)), `every card has a hex --tier-main, got ${JSON.stringify(mains)}`);
    eq(new Set(mains.map((m) => m.toLowerCase())).size, 4, 'the four tiers must not share an accent colour');

    const by = Object.fromEntries(cards.map((c) => [c.dataset.tier, c]));
    // Business pairs blue with muted gold; Full Terminal stays in the gold family.
    ok(/^#c9a86a$/i.test(second(by.business)), 'Business top edge ends in the muted gold');
    ok(second(by.business).toLowerCase() !== main(by.business).toLowerCase(), 'Business is two-tone');
    ok(/^#f5d98a$/i.test(main(by.full)), 'Full Terminal is gold');

    for (const c of cards) {
      ok(contrast(main(c), CARD_BG) >= 4.5, `${c.dataset.tier} accent ${main(c)} must reach AA contrast (4.5) on the card, got ${contrast(main(c), CARD_BG).toFixed(2)}`);
      ok(/^\d+,\d+,\d+$/.test(c.style.getPropertyValue('--tier-rgb')), 'rgb triplet present for the translucent washes');
      // The accent is actually applied to the label and icon, not just declared.
      const label = qa(c, 'div').find((d) => d.children.length === 0 && /^(Vayu |Full Terminal)/.test(d.textContent));
      ok(label, `${c.dataset.tier} label element found`);
      eq(label.style.color.toLowerCase(), hexToRgb(main(c)), `${c.dataset.tier} label uses its accent`);
      ok(q(c, 'svg').getAttribute('stroke').toLowerCase() === main(c).toLowerCase(), `${c.dataset.tier} icon stroke uses its accent`);
    }

    // Behaviour is unchanged: each card's button selects its own tier.
    for (const c of cards) await click(q(c, '.vayu-tier-enter'));
    eq(picked, ['business', 'agri', 'remote_sensing', 'full']);
    has(text(cards[3]), 'Nothing hidden or gated');
    } finally { await unmount(); globalThis.IntersectionObserver = prevIO; }
  });
}
