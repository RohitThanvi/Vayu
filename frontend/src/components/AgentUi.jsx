/**
 * AgentUi.jsx - the look of the Vayu agent: one stylesheet, a small icon set and the opening hero.
 *
 * Direction (taken from the Vayu agent demo video): pure black ground with a faint world behind the opening screen; Playfair Display (serif) for headlines, tool names and the big numbers, DM Sans for everything else;
 * champagne gold (the Vayu mark) for brand, primary actions and "running"; grey glass cards with a thin gold edge for what the agent understood and executed; and a warm ivory "paper" sheet for each result,
 * so the numbers read like a printed brief. Buttons are pills. The opening hero is a night-side globe (the repo's real night-lights texture, slowly turning) with two orbits and the Vayu mark.
 * All other motion answers an action (focus, press, a step running) and everything stops under prefers-reduced-motion.
 * Plain classes prefixed "vg-" so they cannot collide with the terminal's own CSS; the terminal forces a monospace face with !important, hence the !important on font-family here.
 */
import React from 'react';

export const AGENT_CSS = `
.vg{--ink:#050506;--ink2:#0d0d10;--ivory:#f2ede2;--mist:#a8a396;--faint:#75726a;--gold:#e8c27a;--gold2:#b98530;--ice:#9cc3e6;--line:rgba(255,255,255,.1);--glass:rgba(26,26,30,.72);
  --c:232,194,122;color:var(--ivory);-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
.vg,.vg *{box-sizing:border-box;font-family:'DM Sans',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif !important}
.vg .vg-serif,.vg .vg-serif *{font-family:'Playfair Display','Iowan Old Style','Palatino Linotype',Georgia,serif !important;font-weight:400;font-variant-numeric:lining-nums}
.vg button{font:inherit;color:inherit}
.vg button:focus-visible,.vg textarea:focus-visible,.vg input:focus-visible{outline:2px solid rgba(232,194,122,.85);outline-offset:2px}

/* ground: black, a faint world, two slow warm light pools and film grain */
.vg-root{position:fixed;inset:0;z-index:3000;display:flex;flex-direction:column;background:var(--ink);overflow:hidden}
.vg-bg{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.vg-bg::before,.vg-bg::after{content:"";position:absolute;width:80vmax;height:80vmax;border-radius:50%;filter:blur(50px);animation:vgDrift 34s ease-in-out infinite alternate}
.vg-bg::before{left:-46vmax;top:-56vmax;background:radial-gradient(closest-side,rgba(232,194,122,.09),transparent 70%)}
.vg-bg::after{right:-50vmax;bottom:-60vmax;background:radial-gradient(closest-side,rgba(232,194,122,.06),transparent 70%);animation-direction:alternate-reverse}
.vg-world{position:absolute;left:0;right:0;top:0;height:66%;opacity:0;transition:opacity .9s ease;background:url(/earth/earth_atmos_2048.jpg) center 6%/cover no-repeat;filter:grayscale(1) contrast(1.2) brightness(.5);
  -webkit-mask-image:linear-gradient(#000 0,transparent 92%);mask-image:linear-gradient(#000 0,transparent 92%)}
.vg-world[data-empty="true"]{opacity:.22}
.vg-grain{position:absolute;inset:0;opacity:.06;mix-blend-mode:overlay;background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='180' height='180'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 1 0 0 0 0 1 0 0 0 0 1 0 0 0 .7 0'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>")}

/* header: the back button, and the Vayu mark in a gold tile */
.vg-head{position:relative;z-index:2;flex:none;display:flex;align-items:center;justify-content:space-between;min-height:62px;padding:calc(10px + env(safe-area-inset-top,0px)) 14px 8px}
.vg-back{position:relative;z-index:1;display:inline-flex;align-items:center;gap:6px;height:38px;padding:0 15px 0 10px;border-radius:999px;border:1px solid rgba(255,255,255,.16);background:rgba(255,255,255,.05);color:var(--mist);font-size:14px;cursor:pointer;transition:background .2s,color .2s,border-color .2s,transform .15s}
.vg-back:hover{background:rgba(255,255,255,.1);color:var(--ivory);border-color:rgba(232,194,122,.45)}
.vg-back:active{transform:scale(.97)}
.vg-logo-tile{position:absolute;left:50%;top:calc(8px + env(safe-area-inset-top,0px));transform:translateX(-50%);width:44px;height:44px;border-radius:13px;display:grid;place-items:center;background:linear-gradient(145deg,#fbe3ad,#e3b160 55%,#bf8a36);border:1px solid rgba(255,255,255,.45);box-shadow:0 8px 26px rgba(232,194,122,.3),inset 0 1px 0 rgba(255,255,255,.6)}
.vg-logo-tile img{filter:brightness(0) opacity(.78)}
.vg-head-gap{width:80px}

/* the conversation */
.vg-scroll{position:relative;z-index:1;flex:1;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:rgba(232,194,122,.25) transparent;padding:6px 0 18px}
.vg-scroll::-webkit-scrollbar{width:8px}.vg-scroll::-webkit-scrollbar-thumb{background:rgba(232,194,122,.22);border-radius:8px}
.vg-col{max-width:720px;margin:0 auto;padding:0 16px}
.vg-msg{animation:vgFade .2s ease both}
.vg-user{display:flex;justify-content:flex-end;margin:18px 0 8px}
.vg-user>div{max-width:84%;padding:12px 18px;border-radius:22px 22px 6px 22px;font-size:15.5px;line-height:1.5;white-space:pre-wrap;overflow-wrap:anywhere;color:#2a2112;background:linear-gradient(135deg,#fff8e2,#f2dba6);border:1px solid rgba(255,255,255,.55);box-shadow:0 12px 34px rgba(232,194,122,.22),inset 0 1px 0 rgba(255,255,255,.7)}
.vg-agent{display:flex;gap:12px;margin:14px 0}
.vg-av{flex:none;width:28px;height:28px;border-radius:50%;display:grid;place-items:center;background:rgba(232,194,122,.08);border:1px solid rgba(232,194,122,.3)}
.vg-agent>div:last-child{flex:1;min-width:0;font-size:15.5px;line-height:1.6;color:var(--ivory);white-space:pre-wrap;overflow-wrap:anywhere;padding-top:2px}

/* hero (the opening screen) */
.vg-hero{text-align:center;padding:2vh 0 6px}
.vg-name{font-size:30px;line-height:1.1;letter-spacing:.02em;color:var(--ivory)}
.vg-name em{font-style:italic;letter-spacing:0}
.vg-title{font-size:28px;line-height:1.2;font-weight:400 !important;margin:14px auto 0;max-width:520px;color:var(--ivory)}
.vg-lede{max-width:460px;margin:12px auto 0;font-size:14.5px;line-height:1.6;color:var(--mist)}
.vg-globe{--tw:340px;position:relative;width:214px;height:214px;margin:22px auto 0;perspective:760px;animation:vgFade .9s ease both}
.vg-disc{position:absolute;inset:22px;border-radius:50%;overflow:hidden;background:radial-gradient(circle at 30% 26%,#1d3158 0%,#0c1530 50%,#050916 100%);
  box-shadow:inset -24px -18px 44px rgba(0,0,0,.72),inset 7px 7px 22px rgba(156,195,230,.14),0 0 70px rgba(232,194,122,.12),0 0 0 1px rgba(232,194,122,.2)}
.vg-disc::before{content:"";position:absolute;inset:0;border-radius:50%;background:url(/earth/earth_lights_2048.png) 0 0/auto 100% repeat-x;mix-blend-mode:screen;opacity:.95;animation:vgTex 80s linear infinite}
.vg-disc svg{position:absolute;inset:0;width:100%;height:100%;opacity:.3}
.vg-disc::after{content:"";position:absolute;inset:0;border-radius:50%;background:linear-gradient(104deg,transparent 36%,rgba(2,4,10,.66) 100%)}
.vg-ring{position:absolute;inset:-4px;border-radius:50%;border:1px solid rgba(232,194,122,.42);animation:vgFade 1.2s ease .3s both}
.vg-ring.a{transform:rotateX(74deg) rotateY(-16deg)}
.vg-ring.b{inset:-26px;border-color:rgba(232,194,122,.24);transform:rotateX(62deg) rotateY(26deg)}
.vg-ring i{position:absolute;inset:0;border-radius:50%;animation:vgSpin 15s linear infinite}
.vg-ring.b i{animation-duration:23s;animation-direction:reverse}
.vg-ring i::after{content:"";position:absolute;left:50%;top:-3px;width:6px;height:6px;margin-left:-3px;border-radius:50%;background:var(--gold);box-shadow:0 0 12px 3px rgba(232,194,122,.75)}
.vg-ring.b i::after{background:#fff1cf;box-shadow:0 0 10px 2px rgba(255,241,207,.6);width:4px;height:4px;margin-left:-2px;top:-2px}
.vg-mark{position:absolute;left:50%;top:50%;width:70px;height:70px;margin:-35px 0 0 -35px;filter:drop-shadow(0 0 16px rgba(232,194,122,.7));z-index:2}
.vg-suggest-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;max-width:660px;margin:30px auto 0}
.vg-suggest{display:flex;align-items:center;gap:12px;text-align:left;min-height:58px;padding:11px 14px;border-radius:18px;border:1px solid rgba(255,255,255,.12);cursor:pointer;color:var(--ivory);font-size:14.5px;line-height:1.4;
  background:linear-gradient(180deg,rgba(255,255,255,.07),rgba(255,255,255,.02));transition:border-color .2s,box-shadow .25s,transform .15s,background .2s}
.vg-suggest:hover{border-color:rgba(232,194,122,.55);background:linear-gradient(180deg,rgba(232,194,122,.1),rgba(255,255,255,.02));box-shadow:0 10px 34px rgba(232,194,122,.1)}
.vg-suggest:active{transform:scale(.985)}
.vg-ico{flex:none;width:34px;height:34px;border-radius:11px;display:grid;place-items:center;color:var(--gold);background:rgba(232,194,122,.09);border:1px solid rgba(232,194,122,.22)}
.vg-suggest.small{min-height:0;padding:8px 12px;font-size:13.5px;border-radius:14px}
.vg-suggest.small .vg-ico{width:26px;height:26px;border-radius:9px}

/* the plan and the run: grey glass with a gold edge */
.vg-plan,.vg-runcard{position:relative;padding:20px 20px 18px;border-radius:24px;border:1px solid rgba(255,255,255,.17);background:linear-gradient(160deg,rgba(108,111,120,.52),rgba(50,52,58,.7));-webkit-backdrop-filter:blur(16px) saturate(130%);backdrop-filter:blur(16px) saturate(130%);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.18),inset 0 0 0 1px rgba(232,194,122,.1),0 26px 64px rgba(0,0,0,.62),-10px 14px 46px -14px rgba(232,194,122,.34)}
.vg-h{font-size:23px;line-height:1.15;color:var(--ivory)}
.vg-tl{position:relative;margin:16px 0 2px;padding-left:26px}
.vg-tl::before{content:"";position:absolute;left:6px;top:10px;bottom:10px;width:1px;background:linear-gradient(var(--gold),rgba(232,194,122,.12))}
.vg-tl-step{position:relative;margin:0 0 14px}
.vg-tl-step::before{content:"";position:absolute;left:-26px;top:5px;width:12px;height:12px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#fff1cf,#e8c27a 55%,#b98530);box-shadow:0 0 12px rgba(232,194,122,.7)}
.vg-lbl{font-size:15.5px;font-weight:600;color:var(--ivory)}
.vg-where{color:var(--mist);font-weight:400}
.vg-where::before{content:"";display:inline-block;width:3px;height:3px;border-radius:50%;background:var(--faint);margin:0 9px 3px 8px}
.vg-meta{font-size:13px;line-height:1.5;color:var(--gold);margin-top:2px}
.vg-area{display:flex;gap:11px;margin-top:12px;padding:12px 14px;border-radius:14px;background:rgba(8,8,10,.5);border:1px solid rgba(255,255,255,.09);font-size:13.5px;line-height:1.5;color:#c9c4b6}
.vg-area b{color:var(--ivory);font-weight:600}
.vg-area>svg{flex:none;margin-top:2px;color:var(--gold)}
.vg-warn{color:var(--warn,#f0a54a)}
.vg-reasons{margin:14px 0 0;padding:0;list-style:none;font-size:13.5px;line-height:1.5;color:#c9c4b6}
.vg-reasons li{position:relative;padding-left:18px;margin-top:5px}
.vg-reasons li::before{content:"";position:absolute;left:2px;top:.62em;width:6px;height:6px;border-radius:50%;background:var(--gold);opacity:.8}
.vg-fine{font-size:12.5px;line-height:1.5;color:var(--faint);margin-top:12px}
.vg-plan .vg-fine{color:#bdb8aa}
.vg-btnrow{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px;align-items:center}
.vg-plan .vg-btnrow,.vg-runcard .vg-btnrow{justify-content:center}
.vg-btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:42px;padding:0 22px;border-radius:999px;cursor:pointer;font-size:14.5px;font-weight:600;border:1px solid transparent;transition:transform .15s,box-shadow .25s,background .2s,border-color .2s,color .2s}
.vg-btn:active{transform:scale(.97)}
.vg-btn[disabled]{opacity:.55;cursor:default}
.vg-btn.gold{color:#1a1204;background:linear-gradient(145deg,#f7dca0,#e3b160 55%,#b98530);box-shadow:0 10px 28px rgba(232,194,122,.3),inset 0 1px 0 rgba(255,255,255,.55)}
.vg-btn.gold:hover{box-shadow:0 14px 36px rgba(232,194,122,.42),inset 0 1px 0 rgba(255,255,255,.55);transform:translateY(-1px)}
.vg-btn.pill{height:40px;padding:0 26px;font-weight:500;color:var(--ivory);background:linear-gradient(180deg,rgba(255,255,255,.28),rgba(255,255,255,.1));border-color:rgba(232,194,122,.72);box-shadow:inset 0 1px 0 rgba(255,255,255,.3),0 6px 18px rgba(0,0,0,.34)}
.vg-btn.pill:hover:not([disabled]){box-shadow:inset 0 1px 0 rgba(255,255,255,.3),0 0 0 3px rgba(232,194,122,.14),0 8px 24px rgba(232,194,122,.22)}
.vg-btn.ghost{height:38px;padding:0 16px;font-weight:500;font-size:13.5px;color:var(--ivory);background:rgba(255,255,255,.05);border-color:rgba(255,255,255,.14)}
.vg-btn.ghost:hover{background:rgba(255,255,255,.1);border-color:rgba(232,194,122,.4)}
.vg-btn.outline{height:38px;padding:0 18px;font-weight:500;font-size:13.5px;color:var(--gold);background:rgba(232,194,122,.06);border-color:rgba(232,194,122,.55)}
.vg-btn.outline:hover{background:rgba(232,194,122,.14);box-shadow:0 8px 26px rgba(232,194,122,.14)}
.vg-link{display:inline-flex;align-items:center;gap:6px;background:none;border:0;padding:6px 2px;cursor:pointer;color:var(--mist);font-size:13.5px;transition:color .2s}
.vg-link:hover{color:var(--ivory)}
.vg-link svg{transition:transform .2s}
.vg-link[aria-expanded="true"] svg{transform:rotate(180deg)}

/* a run: numbered steps on a rail, inside the card */
.vg-steps{position:relative;margin:14px 0 8px}
.vg-step{position:relative;display:flex;align-items:flex-start;gap:14px;padding:8px 0;font-size:14.5px;color:#c9c4b6}
.vg-step:not(:last-child)::after{content:"";position:absolute;left:12.5px;top:36px;bottom:-8px;width:1px;background:rgba(255,255,255,.14)}
.vg-step[data-step-state="done"]:not(:last-child)::after{background:linear-gradient(rgba(232,194,122,.8),rgba(232,194,122,.18))}
.vg-dot{flex:none;width:26px;height:26px;display:grid;place-items:center;color:#d6d1c3}
.vg-step[data-step-state="running"] .vg-dot{color:var(--gold);filter:drop-shadow(0 0 8px rgba(232,194,122,.75))}
.vg-step[data-step-state="done"] .vg-dot{color:var(--gold)}
.vg-step[data-step-state="error"] .vg-dot{color:#f08a7a}
.vg-spin{animation:vgSpin 1.1s linear infinite}
.vg-st{font-size:13px;color:var(--gold)}
.vg-step[data-step-state="waiting"] .vg-st,.vg-step[data-step-state="cancelled"] .vg-st{color:#a8a396}
.vg-step[data-step-state="running"] .vg-st{background:linear-gradient(90deg,var(--gold) 0%,#fff6e0 50%,var(--gold) 100%);background-size:220% 100%;-webkit-background-clip:text;background-clip:text;color:transparent;animation:vgShimmer 2.1s linear infinite}
.vg-step[data-step-state="done"]{color:var(--ivory)}
.vg-sl{font-weight:600;color:var(--ivory)}
.vg-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}

/* a result: an ivory paper sheet (its own colour variables, so everything inside reads dark-on-light) */
.vg-sheet{--tone:47,125,79;--ivory:#1e1a13;--mist:#6a6456;--faint:#8c8571;--line:rgba(48,38,18,.14);--gold:#8f6212;position:relative;margin:16px 0;padding:18px 22px 14px;border-radius:22px;border:1px solid rgba(255,255,255,.6);overflow:hidden;color:#1e1a13;
  background:linear-gradient(180deg,#fefbf3,#f1eadb);box-shadow:0 26px 70px rgba(0,0,0,.62),0 0 0 1px rgba(232,194,122,.28)}
.vg-sheet[data-tone="warn"]{--tone:168,112,20}
.vg-sheet[data-tone="bad"]{--tone:190,62,46}
.vg-sheet::before{content:"";position:absolute;left:0;right:0;top:0;height:3px;background:linear-gradient(90deg,transparent,rgb(var(--tone)),transparent)}
.vg-sheet-top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.vg .vg-sheet .vg-tool,.vg .vg-sheet .vg-tool *{font-family:'DM Sans',system-ui,sans-serif !important;font-weight:600}
.vg-tool{font-size:14.5px;line-height:1.3;color:var(--ivory)}
.vg-pill{display:inline-flex;align-items:center;gap:7px;padding:4px 12px 4px 10px;border-radius:999px;font-size:12.5px;font-weight:500;color:rgb(var(--tone));background:rgba(var(--tone),.1);border:1px solid rgba(var(--tone),.35);white-space:nowrap}
.vg-pill::before{content:"";width:6px;height:6px;border-radius:50%;background:rgb(var(--tone))}
.vg-place{font-size:12.5px;line-height:1.5;color:var(--mist);margin:6px 0 4px}
.vg-headline{font-size:24px;line-height:1.3;color:var(--ivory);text-align:center;margin:18px 4px 6px}
.vg-note{font-size:13px;color:var(--mist);margin-top:6px;text-align:center}
.vg-stats{display:block;margin:16px 0 0}
.vg-stat{display:flex;justify-content:space-between;align-items:baseline;gap:14px;padding:9px 0;border-top:1px solid var(--line)}
.vg-stat-l{font-size:14px;line-height:1.35;color:var(--mist)}
.vg .vg-sheet .vg-stat-v,.vg .vg-sheet .vg-stat-v *{font-family:'DM Sans',system-ui,sans-serif !important;font-weight:500}
.vg-stat-v{margin:0;font-size:15px;line-height:1.3;color:var(--ivory);font-variant-numeric:tabular-nums lining-nums;white-space:nowrap}
.vg-stat-v small{font-size:inherit;color:inherit;margin-left:3px}
.vg-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px;align-items:center;justify-content:center}
.vg-sheet .vg-btn.pill{color:#3a2c10;background:linear-gradient(180deg,#fff,#f3ecdb);border-color:rgba(160,112,24,.7);box-shadow:inset 0 1px 0 #fff,0 4px 14px rgba(60,44,12,.14)}
.vg-sheet .vg-btn.pill:hover:not([disabled]){box-shadow:inset 0 1px 0 #fff,0 0 0 3px rgba(160,112,24,.14),0 6px 18px rgba(60,44,12,.2)}
.vg-sheet .vg-link{color:#5a5343}
.vg-sheet .vg-link:hover{color:#1e1a13}
.vg-notes{margin-top:10px;padding:14px 16px;border-radius:14px;background:rgba(48,38,18,.05);border:1px solid var(--line);font-size:13.5px;line-height:1.6;color:var(--mist);animation:vgFade .22s ease both}
.vg-notes ul{margin:8px 0 0;padding-left:18px}.vg-notes li{margin-top:4px}
.vg-notes b{color:var(--ivory);font-weight:600}

/* the closing summary: a glass card with the downloads */
.vg-summary{position:relative;margin:20px 0 6px;padding:18px 20px 16px;border-radius:22px;text-align:center;border:1px solid rgba(255,255,255,.17);background:linear-gradient(160deg,rgba(108,111,120,.46),rgba(50,52,58,.62));-webkit-backdrop-filter:blur(16px) saturate(130%);backdrop-filter:blur(16px) saturate(130%);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.16),0 22px 56px rgba(0,0,0,.55),-8px 12px 40px -14px rgba(232,194,122,.28)}
.vg-sum{font-size:21px;line-height:1.3;color:var(--ivory);white-space:pre-wrap}
.vg-summary .vg-fine{color:#bdb8aa}
.vg-summary .vg-btnrow{justify-content:center;flex-direction:column}
.vg-summary .vg-btn.pill{padding:0 16px;white-space:nowrap}
.vg-thinking{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:10px;margin:18px 0;font-size:14px;color:var(--mist)}
.vg-dots{display:inline-flex;gap:6px}.vg-dots i{width:8px;height:8px;border-radius:50%;background:var(--gold);animation:vgDot 1.2s ease-in-out infinite}
.vg-dots i:nth-child(2){animation-delay:.15s}.vg-dots i:nth-child(3){animation-delay:.3s}

/* the composer: dark glass, a gold send key */
.vg-dock{position:relative;z-index:2;flex:none;padding:10px 14px calc(12px + env(safe-area-inset-bottom,0px))}
.vg-dock::before{content:"";position:absolute;left:0;right:0;top:-34px;height:34px;pointer-events:none;background:linear-gradient(to top,var(--ink),transparent)}
.vg-composer{max-width:720px;margin:0 auto;display:flex;align-items:flex-end;gap:8px;padding:8px 8px 8px 20px;border-radius:24px;background:var(--glass);-webkit-backdrop-filter:blur(20px) saturate(160%);backdrop-filter:blur(20px) saturate(160%);
  border:1px solid rgba(255,255,255,.2);box-shadow:0 20px 56px rgba(0,0,0,.6),inset 0 1px 0 rgba(255,255,255,.1);transition:border-color .25s,box-shadow .3s}
.vg-composer:focus-within{border-color:rgba(232,194,122,.65);box-shadow:0 20px 56px rgba(0,0,0,.6),0 0 0 4px rgba(232,194,122,.1),0 0 44px rgba(232,194,122,.16),inset 0 1px 0 rgba(255,255,255,.1)}
.vg-composer textarea{flex:1;min-width:0;resize:none;background:transparent;border:0;outline:0;color:var(--ivory);font-size:16px;line-height:1.45;padding:11px 0;max-height:140px}
.vg-composer textarea:focus-visible{outline:0}
.vg-composer textarea::placeholder{color:var(--faint)}
.vg-send{flex:none;width:46px;height:46px;border-radius:15px;border:0;display:grid;place-items:center;cursor:pointer;color:#1a1204;background:linear-gradient(145deg,#f9e0a8,#e5b564 55%,#bf8a36);box-shadow:0 8px 22px rgba(232,194,122,.38),inset 0 1px 0 rgba(255,255,255,.6);transition:transform .15s,box-shadow .25s,background .25s,color .25s}
.vg-send:hover:not(:disabled){transform:translateY(-1px);box-shadow:0 12px 28px rgba(232,194,122,.5),inset 0 1px 0 rgba(255,255,255,.6)}
.vg-send:active:not(:disabled){transform:scale(.93)}
.vg-send:disabled{cursor:default;background:rgba(255,255,255,.07);color:var(--faint);box-shadow:none}
.vg-legal{max-width:720px;margin:9px auto 0;text-align:center;font-size:12px;color:var(--faint);line-height:1.4}

/* the map-only view: frosted light chips over the map */
.vg-mapbtn{position:absolute;z-index:1000;display:inline-flex;align-items:center;gap:6px;height:38px;padding:0 16px 0 11px;border-radius:999px;border:1px solid rgba(255,255,255,.22);background:rgba(16,16,20,.78);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);color:var(--ivory);font-size:14px;cursor:pointer;box-shadow:0 8px 24px rgba(0,0,0,.4)}
.vg-mapbtn:hover{border-color:rgba(232,194,122,.6)}
.vg-maptitle{position:absolute;z-index:1000;top:12px;left:50%;transform:translateX(-50%);max-width:min(60vw,540px);padding:9px 22px 8px;border-radius:18px;text-align:center;color:#1e1a13;background:rgba(240,238,233,.88);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);border:1px solid rgba(255,255,255,.65);box-shadow:0 10px 30px rgba(0,0,0,.4)}
.vg-maptitle .vg-t{font-size:17px;line-height:1.25}
.vg-maptitle .vg-p{font-size:12px;color:#5f594a;margin-top:2px}
.vg-legend{position:absolute;z-index:1000;left:12px;bottom:28px;width:min(300px,82vw);padding:12px 14px 12px;border-radius:16px;color:#1e1a13;background:rgba(240,238,233,.9);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);border:1px solid rgba(255,255,255,.65);box-shadow:0 14px 36px rgba(0,0,0,.45);font-size:13px}
.vg-legend-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;font-weight:600}
.vg-legend-x{width:26px;height:26px;border-radius:50%;border:0;background:rgba(48,38,18,.08);color:#3a3326;cursor:pointer;display:grid;place-items:center}
.vg-legend-x:hover{background:rgba(48,38,18,.16)}
.vg-legend-row{display:flex;align-items:center;gap:9px;margin-bottom:5px;font-size:13px}
.vg-legend-sw{width:15px;height:15px;border-radius:4px;border:1px solid rgba(30,26,19,.35);flex:none}
.vg-legend-op{display:flex;align-items:center;gap:9px;margin-top:8px;font-size:12.5px;color:#5f594a}
.vg-legend-op input{flex:1;accent-color:#a8761c}
.vg-legend-note{font-size:11px;line-height:1.4;color:#6a6456;margin-top:8px}
.vg-map .leaflet-control-zoom a{background:rgba(16,16,20,.82);color:#f2ede2;border-color:rgba(255,255,255,.14)}
.vg-map .leaflet-control-attribution{background:rgba(16,16,20,.6);color:#a8a396}.vg-map .leaflet-control-attribution a{color:#cbb98a}

/* the launcher on the terminal */
.vg-launch{transition:transform .2s,box-shadow .3s}
.vg-launch:hover{transform:translateX(-50%) scale(1.07) !important}
.vg-launch:active{transform:translateX(-50%) scale(.95) !important}
.vg-launch::before{content:"";position:absolute;inset:-4px;border-radius:50%;pointer-events:none;background:conic-gradient(from 0deg,transparent 0 66%,rgba(246,220,164,.95) 84%,transparent 100%);
  -webkit-mask:radial-gradient(farthest-side,transparent calc(100% - 2px),#000 calc(100% - 1.5px));mask:radial-gradient(farthest-side,transparent calc(100% - 2px),#000 calc(100% - 1.5px));animation:vgSpin 7s linear infinite}

@keyframes vgFade{from{opacity:0}to{opacity:1}}
@keyframes vgSpin{to{transform:rotate(360deg)}}
@keyframes vgTex{to{background-position:calc(var(--tw) * -1) 0}}
@keyframes vgShimmer{from{background-position:120% 0}to{background-position:-120% 0}}
@keyframes vgDot{0%,80%,100%{transform:translateY(0);opacity:.45}40%{transform:translateY(-5px);opacity:1}}
@keyframes vgDrift{from{transform:translate3d(0,0,0)}to{transform:translate3d(6vmax,4vmax,0)}}

@media (max-width:560px){
  .vg-suggest-grid{grid-template-columns:1fr}
  .vg-name{font-size:27px}.vg-title{font-size:25px}
  .vg-globe{--tw:288px;width:182px;height:182px}.vg-disc{inset:19px}
  .vg-mark{width:60px;height:60px;margin:-30px 0 0 -30px}
  .vg-plan,.vg-runcard,.vg-sheet{padding-left:16px;padding-right:16px;border-radius:20px}
  .vg-headline{font-size:22px}.vg-sum{font-size:20px}
  .vg-maptitle{top:58px;max-width:88vw}
}
@media (prefers-reduced-motion:reduce){
  .vg *,.vg *::before,.vg *::after,.vg-bg::before,.vg-bg::after,.vg-launch::before{animation:none !important;transition:none !important}
}
`;

/** Puts the stylesheet in <head> once (not inside the chat's own markup, so the chat's text stays just its text). */
export function AgentStyles() {
  React.useEffect(() => {
    if (typeof document === 'undefined' || document.getElementById('vayu-agent-css')) return;
    const el = document.createElement('style');
    el.id = 'vayu-agent-css';
    el.textContent = AGENT_CSS;
    document.head.appendChild(el);
  }, []);
  return null;
}

const P = {
  leaf: 'M5 19c0-8 5-13.5 14-14.5 0 9-5 14.5-13 14.5M5 19l8-8',
  building: 'M4 20V9l7-4v15M11 20V11l9 3v6M3 20h18M7 12h1M7 15h1M15 16h1M15 18h1',
  thermo: 'M10 14.5V5.5a2 2 0 1 1 4 0v9a4 4 0 1 1-4 0zM12 9v7',
  drop: 'M12 3c4 5 6 8 6 11.2a6 6 0 0 1-12 0C6 11 8 8 12 3z',
  flame: 'M12 3c1 4 5.5 5.5 5.5 10.5a5.5 5.5 0 0 1-11 0c0-2.2 1-3.5 2.2-4.6.1 2 1 3 2.2 3C10.5 8.6 10 6 12 3z',
  moon: 'M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z',
  snow: 'M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9M9.5 4.5L12 7l2.5-2.5M9.5 19.5L12 17l2.5 2.5',
  wind: 'M3 9h10a3 3 0 1 0-3-3M3 15h14a3 3 0 1 1-3 3M3 12h8',
  mountain: 'M3 19l6.5-11 4 6.5 2.5-3.5 5 8z',
  layers: 'M12 3l9 5-9 5-9-5 9-5zM3 12.5l9 5 9-5M3 16.5l9 5 9-5',
  wave: 'M2 9c2.5 0 2.5 2 5 2s2.5-2 5-2 2.5 2 5 2 2.5-2 5-2M2 15c2.5 0 2.5 2 5 2s2.5-2 5-2 2.5 2 5 2 2.5-2 5-2',
  chart: 'M4 19V5M4 19h16M8 15l3-4 3 2 4-6',
  pin: 'M12 21s-6-5.5-6-11a6 6 0 1 1 12 0c0 5.5-6 11-6 11zM12 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
  map: 'M9 4L3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14',
  download: 'M12 4v11M7 11l5 5 5-5M5 20h14',
  play: 'M8 5.5l11 6.5-11 6.5z',
  up: 'M12 19V5M6 11l6-6 6 6',
  left: 'M15 5l-7 7 7 7',
  down: 'M6 9l6 6 6-6',
  stop: 'M7 7h10v10H7z',
  check: 'M5 12.5l4.5 4.5L19 7',
  alert: 'M12 6.5v7M12 17.4v.1',
  dash: 'M7 12h10',
  x: 'M6 6l12 12M18 6L6 18',
  send: 'M3.5 11.2L20.5 3.5l-6.6 17-3.1-7.2-7.3-2.1zM10.8 13.3L20.5 3.5',
};

export function Icon({ name, size = 18, stroke = 1.7, style }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={style}>
      <path d={P[name] || P.pin} />
    </svg>
  );
}

const ICON_RULES = [
  [/ocean|\bsea\b|plankton|fishing/, 'wave'],            // first: "ocean temperature" is the sea, not a thermometer
  [/forest|tree|vegetation|green|leaf/, 'leaf'], [/built|urban|city|construction|sprawl/, 'building'], [/temperature|hotter|\bhot\b|heat/, 'thermo'], [/flood|water|lake|reservoir/, 'drop'],
  [/fire|burn/, 'flame'], [/night|light/, 'moon'], [/snow|glacier|\bice\b/, 'snow'], [/air|pollut|no2|smog|haze/, 'wind'], [/elevation|terrain|slope|mountain|how high/, 'mountain'],
  [/land cover|land use|worldcover/, 'layers'], [/ndvi|index|trend|month/, 'chart'],
];
export function iconFor(text) {
  const t = String(text || '').toLowerCase();
  const hit = ICON_RULES.find(([re]) => re.test(t));
  return hit ? hit[1] : 'pin';
}

/** Step mark on the run rail. Waiting = dashed ring, running = a turning arc, done = check, failed = mark, stopped = dash. `n` (the step number) is drawn inside the ring while the step is waiting or running. */
export function StepDot({ state, n }) {
  const num = n != null ? <text x="13" y="17.2" textAnchor="middle" fontSize="11.5" fontWeight="600" fill="currentColor" stroke="none">{n}</text> : null;
  if (state === 'running') {
    return (
      <svg className="vg-spin" width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true"><circle cx="13" cy="13" r="10" stroke="currentColor" strokeOpacity=".25" strokeWidth="2" /><path d="M13 3a10 10 0 0 1 10 10" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" /></svg>
    );
  }
  if (state === 'done') return <svg width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true"><circle cx="13" cy="13" r="10.5" fill="rgba(232,194,122,.16)" stroke="currentColor" strokeWidth="1.4" /><path d="M8.2 13.3l3.4 3.4 6.4-6.9" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" /></svg>;
  if (state === 'error') return <svg width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true"><circle cx="13" cy="13" r="10.5" fill="rgba(240,138,122,.12)" stroke="currentColor" strokeWidth="1.4" /><path d="M13 8v6M13 17.3v.1" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>;
  if (state === 'cancelled') return <svg width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true"><circle cx="13" cy="13" r="10.5" stroke="currentColor" strokeWidth="1.4" /><path d="M9 13h8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>;
  return <svg width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true"><circle cx="13" cy="13" r="10.5" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2.4 3.2" />{num}</svg>;
}

/** The opening hero: a night-side globe (the repo's real night-lights texture, slowly turning), two thin orbits with a satellite each, and the Vayu mark in the middle. */
export function Hero() {
  return (
    <div className="vg-globe" data-agent-globe aria-hidden="true">
      <div className="vg-ring b"><i /></div>
      <div className="vg-disc">
        <svg viewBox="-50 -50 100 100" fill="none" stroke="rgb(156,195,230)" strokeWidth=".35">
          <circle r="49.5" /><ellipse rx="34" ry="49.5" /><ellipse rx="17" ry="49.5" /><path d="M0-49.5V49.5" />
          <ellipse cy="-30" rx="40" ry="6" /><ellipse cy="-10" rx="48" ry="8" /><ellipse cy="12" rx="48" ry="8" /><ellipse cy="32" rx="39" ry="6" />
        </svg>
      </div>
      <div className="vg-ring a"><i /></div>
      <img className="vg-mark" src="/logo.png" alt="" width="70" height="70" />
    </div>
  );
}
