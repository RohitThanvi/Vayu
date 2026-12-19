/**
 * AgentUi.jsx - the look of the Vayu agent: one stylesheet, a small icon set and the opening hero.
 *
 * Direction ("night pass"): the agent is a quiet observatory looking down at Earth at night. Ink-blue ground, ivory text, champagne gold (the Vayu mark) only for brand, primary actions and "running".
 * Fraunces (an optical-size serif with clear figures: Instrument Serif was tried and its 1 reads as a lowercase l) carries headlines, tool names and the big numbers; DM Sans carries everything else. Glass (blur) is used on the two surfaces that float over scrolling content (header, composer).
 * The single memorable element is the hero: a night-side globe whose city lights come on one after another, with a thin orbit and a satellite. All other motion answers an action (focus, press,
 * a step running) and everything stops under prefers-reduced-motion.
 * Plain classes prefixed "vg-" so they cannot collide with the terminal's own CSS; the terminal forces a monospace face with !important, hence the !important on font-family here.
 */
import React from 'react';

export const AGENT_CSS = `
.vg{--ink:#060912;--ink2:#0b1120;--ivory:#ede7d9;--mist:#8f98ad;--faint:#5c6580;--gold:#e2b56a;--gold2:#b07a2c;--ice:#9cc3e6;--line:rgba(255,255,255,.08);--glass:rgba(14,21,38,.66);
  --c:226,181,106;color:var(--ivory);-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
.vg,.vg *{box-sizing:border-box;font-family:'DM Sans',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif !important}
.vg .vg-serif,.vg .vg-serif *{font-family:'Fraunces','Iowan Old Style','Palatino Linotype',Georgia,serif !important;font-weight:380;font-optical-sizing:auto;font-variant-numeric:lining-nums}
.vg button{font:inherit;color:inherit}
.vg button:focus-visible,.vg textarea:focus-visible{outline:2px solid rgba(226,181,106,.85);outline-offset:2px}

/* ground: ink, two slow light pools, a fine graticule and film grain */
.vg-root{position:fixed;inset:0;z-index:3000;display:flex;flex-direction:column;background:var(--ink);overflow:hidden}
.vg-bg{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.vg-bg::before,.vg-bg::after{content:"";position:absolute;width:90vmax;height:90vmax;border-radius:50%;filter:blur(40px);animation:vgDrift 34s ease-in-out infinite alternate}
.vg-bg::before{left:-48vmax;top:-58vmax;background:radial-gradient(closest-side,rgba(226,181,106,.13),transparent 70%)}
.vg-bg::after{right:-52vmax;bottom:-62vmax;background:radial-gradient(closest-side,rgba(156,195,230,.10),transparent 70%);animation-direction:alternate-reverse}
.vg-grid{position:absolute;inset:0;background-image:linear-gradient(rgba(156,195,230,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(156,195,230,.045) 1px,transparent 1px);background-size:64px 64px;
  -webkit-mask-image:radial-gradient(ellipse at 50% 30%,#000 0,transparent 68%);mask-image:radial-gradient(ellipse at 50% 30%,#000 0,transparent 68%)}
.vg-grain{position:absolute;inset:0;opacity:.07;mix-blend-mode:overlay;background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='180' height='180'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 1 0 0 0 0 1 0 0 0 0 1 0 0 0 .7 0'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>")}

/* header: glass, one gold hairline */
.vg-head{position:relative;z-index:2;flex:none;display:flex;align-items:center;gap:14px;padding:calc(10px + env(safe-area-inset-top,0px)) 14px 10px;background:rgba(8,12,24,.55);-webkit-backdrop-filter:blur(18px) saturate(150%);backdrop-filter:blur(18px) saturate(150%)}
.vg-head::after{content:"";position:absolute;left:0;right:0;bottom:0;height:1px;background:linear-gradient(90deg,transparent,rgba(226,181,106,.45),transparent)}
.vg-back{display:inline-flex;align-items:center;gap:6px;height:36px;padding:0 14px 0 10px;border-radius:999px;border:1px solid var(--line);background:rgba(255,255,255,.04);color:var(--mist);font-size:14px;cursor:pointer;transition:background .2s,color .2s,border-color .2s,transform .15s}
.vg-back:hover{background:rgba(255,255,255,.08);color:var(--ivory);border-color:rgba(226,181,106,.35)}
.vg-back:active{transform:scale(.97)}
.vg-brand{display:flex;align-items:center;gap:11px;line-height:1}
.vg-brand img{filter:drop-shadow(0 0 8px rgba(226,181,106,.45))}
.vg-wordmark{font-size:22px;font-weight:500 !important;letter-spacing:.34em;background:linear-gradient(180deg,#f6dca4,#d9a24f 60%,#b07a2c);-webkit-background-clip:text;background-clip:text;color:transparent;padding-left:.34em;margin-left:-.34em}
.vg-sub{font-size:15px;font-style:italic;color:var(--mist);margin-top:2px}

/* the conversation */
.vg-scroll{position:relative;z-index:1;flex:1;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:rgba(226,181,106,.25) transparent;padding:6px 0 18px}
.vg-scroll::-webkit-scrollbar{width:8px}.vg-scroll::-webkit-scrollbar-thumb{background:rgba(226,181,106,.22);border-radius:8px}
.vg-col{max-width:760px;margin:0 auto;padding:0 16px}
.vg-msg{animation:vgFade .2s ease both}
.vg-user{display:flex;justify-content:flex-end;margin:18px 0 8px}
.vg-user>div{max-width:84%;padding:11px 16px;border-radius:20px 20px 6px 20px;font-size:15.5px;line-height:1.5;white-space:pre-wrap;overflow-wrap:anywhere;background:linear-gradient(145deg,rgba(226,181,106,.20),rgba(226,181,106,.07));border:1px solid rgba(226,181,106,.30);box-shadow:0 8px 28px rgba(0,0,0,.28)}
.vg-agent{display:flex;gap:12px;margin:14px 0}
.vg-av{flex:none;width:28px;height:28px;border-radius:50%;display:grid;place-items:center;background:rgba(226,181,106,.08);border:1px solid rgba(226,181,106,.28)}
.vg-agent>div:last-child{flex:1;min-width:0;font-size:15.5px;line-height:1.6;color:var(--ivory);white-space:pre-wrap;overflow-wrap:anywhere;padding-top:2px}

/* hero (the memorable moment) */
.vg-hero{text-align:center;padding:5vh 0 6px}
.vg-globe{position:relative;width:196px;height:196px;margin:0 auto;perspective:760px;animation:vgFade .9s ease both}
.vg-disc{position:absolute;inset:18px;border-radius:50%;overflow:hidden;background:radial-gradient(circle at 30% 26%,#1f2f55 0%,#0f1a34 46%,#070c1b 100%);
  box-shadow:inset -22px -16px 40px rgba(0,0,0,.7),inset 7px 7px 22px rgba(156,195,230,.12),0 0 70px rgba(226,181,106,.13),0 0 0 1px rgba(226,181,106,.22)}
.vg-disc svg{position:absolute;inset:0;width:100%;height:100%;opacity:.55}
.vg-disc::after{content:"";position:absolute;inset:0;border-radius:50%;background:linear-gradient(104deg,transparent 38%,rgba(2,4,10,.62) 100%)}
.vg-city{position:absolute;border-radius:50%;background:#ffe2a6;opacity:0;box-shadow:0 0 6px 1px rgba(255,205,120,.85),0 0 14px 3px rgba(226,181,106,.35);animation:vgLightIn .8s ease both,vgTwinkle 4.6s ease-in-out 1.6s infinite}
.vg-ring{position:absolute;inset:-6px;border-radius:50%;border:1px solid rgba(226,181,106,.30);animation:vgFade 1.2s ease .3s both}
.vg-ring.a{transform:rotateX(74deg) rotateY(-16deg)}
.vg-ring.b{inset:-26px;border-color:rgba(156,195,230,.18);transform:rotateX(62deg) rotateY(26deg)}
.vg-ring i{position:absolute;inset:0;border-radius:50%;animation:vgSpin 15s linear infinite}
.vg-ring.b i{animation-duration:23s;animation-direction:reverse}
.vg-ring i::after{content:"";position:absolute;left:50%;top:-3px;width:6px;height:6px;margin-left:-3px;border-radius:50%;background:var(--gold);box-shadow:0 0 12px 3px rgba(226,181,106,.75)}
.vg-ring.b i::after{background:var(--ice);box-shadow:0 0 10px 2px rgba(156,195,230,.7);width:4px;height:4px;margin-left:-2px;top:-2px}
.vg-mark{position:absolute;left:50%;top:50%;width:54px;height:54px;margin:-27px 0 0 -27px;filter:drop-shadow(0 0 14px rgba(226,181,106,.65));z-index:2}
.vg-title{font-size:38px;line-height:1.1;letter-spacing:-.018em;font-weight:340 !important;margin:20px auto 0;max-width:560px;color:var(--ivory)}
.vg-lede{max-width:500px;margin:12px auto 0;font-size:15px;line-height:1.6;color:var(--mist)}
.vg-suggest-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;max-width:660px;margin:30px auto 0}
.vg-suggest{display:flex;align-items:center;gap:12px;text-align:left;min-height:58px;padding:11px 14px;border-radius:16px;border:1px solid var(--line);cursor:pointer;color:var(--ivory);font-size:14.5px;line-height:1.4;
  background:linear-gradient(180deg,rgba(255,255,255,.05),rgba(255,255,255,.015));transition:border-color .2s,box-shadow .25s,transform .15s,background .2s}
.vg-suggest:hover{border-color:rgba(226,181,106,.5);background:linear-gradient(180deg,rgba(226,181,106,.09),rgba(255,255,255,.02));box-shadow:0 10px 34px rgba(226,181,106,.09)}
.vg-suggest:active{transform:scale(.985)}
.vg-ico{flex:none;width:34px;height:34px;border-radius:11px;display:grid;place-items:center;color:var(--gold);background:rgba(226,181,106,.09);border:1px solid rgba(226,181,106,.2)}
.vg-suggest.small{min-height:0;padding:8px 12px;font-size:13.5px;border-radius:13px}
.vg-suggest.small .vg-ico{width:26px;height:26px;border-radius:9px}

/* the plan: a short brief with a timeline */
.vg-plan{padding:20px 20px 18px;border-radius:22px;border:1px solid var(--line);background:linear-gradient(180deg,rgba(255,255,255,.055),rgba(255,255,255,.018));box-shadow:0 22px 60px rgba(0,0,0,.4),inset 0 1px 0 rgba(255,255,255,.05)}
.vg-h{font-size:24px;line-height:1.15;color:var(--ivory)}
.vg-tl{position:relative;margin:16px 0 2px;padding-left:24px}
.vg-tl::before{content:"";position:absolute;left:5px;top:10px;bottom:10px;width:1px;background:linear-gradient(var(--gold),rgba(226,181,106,.08))}
.vg-tl-step{position:relative;margin:0 0 14px}
.vg-tl-step::before{content:"";position:absolute;left:-24px;top:6px;width:11px;height:11px;border-radius:50%;background:var(--ink);border:1.5px solid var(--gold);box-shadow:0 0 10px rgba(226,181,106,.45)}
.vg-lbl{font-size:15.5px;font-weight:500;color:var(--ivory)}
.vg-where{color:var(--mist)}
.vg-where::before{content:"";display:inline-block;width:3px;height:3px;border-radius:50%;background:var(--faint);margin:0 9px 3px 8px}
.vg-meta{font-size:13px;line-height:1.5;color:var(--mist);margin-top:2px}
.vg-area{display:flex;gap:11px;margin-top:12px;padding:12px 14px;border-radius:14px;background:rgba(5,8,18,.55);border:1px solid var(--line);font-size:13.5px;line-height:1.5;color:var(--mist)}
.vg-area b{color:var(--ivory);font-weight:600}
.vg-area>svg{flex:none;margin-top:2px;color:var(--gold)}
.vg-warn{color:var(--warn,#f0a54a)}
.vg-reasons{margin:14px 0 0;padding:0;list-style:none;font-size:13.5px;line-height:1.5;color:var(--mist)}
.vg-reasons li{position:relative;padding-left:18px;margin-top:5px}
.vg-reasons li::before{content:"";position:absolute;left:2px;top:.62em;width:6px;height:6px;border-radius:50%;background:var(--ice);opacity:.8}
.vg-fine{font-size:12.5px;line-height:1.5;color:var(--faint);margin-top:12px}
.vg-btnrow{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px;align-items:center}
.vg-btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:42px;padding:0 20px;border-radius:14px;cursor:pointer;font-size:14.5px;font-weight:600;border:1px solid transparent;transition:transform .15s,box-shadow .25s,background .2s,border-color .2s,color .2s}
.vg-btn:active{transform:scale(.97)}
.vg-btn[disabled]{opacity:.55;cursor:default}
.vg-btn.gold{color:#1a1204;background:linear-gradient(145deg,#f3d595,#dba650 55%,#b07a2c);box-shadow:0 10px 28px rgba(226,181,106,.30),inset 0 1px 0 rgba(255,255,255,.55)}
.vg-btn.gold:hover{box-shadow:0 14px 36px rgba(226,181,106,.42),inset 0 1px 0 rgba(255,255,255,.55);transform:translateY(-1px)}
.vg-btn.ghost{height:38px;padding:0 15px;font-weight:500;font-size:13.5px;color:var(--ivory);background:rgba(255,255,255,.04);border-color:var(--line)}
.vg-btn.ghost:hover{background:rgba(255,255,255,.08);border-color:rgba(226,181,106,.35)}
.vg-btn.outline{height:38px;padding:0 15px;font-weight:500;font-size:13.5px;color:var(--gold);background:rgba(226,181,106,.06);border-color:rgba(226,181,106,.5)}
.vg-btn.outline:hover{background:rgba(226,181,106,.14);box-shadow:0 8px 26px rgba(226,181,106,.14)}
.vg-link{display:inline-flex;align-items:center;gap:6px;background:none;border:0;padding:6px 2px;cursor:pointer;color:var(--mist);font-size:13.5px;transition:color .2s}
.vg-link:hover{color:var(--ivory)}
.vg-link svg{transition:transform .2s}
.vg-link[aria-expanded="true"] svg{transform:rotate(180deg)}

/* a run: steps on a rail */
.vg-steps{position:relative;margin:8px 0 12px}
.vg-step{position:relative;display:flex;align-items:flex-start;gap:12px;padding:6px 0;font-size:14.5px;color:var(--mist)}
.vg-step:not(:last-child)::after{content:"";position:absolute;left:9.5px;top:28px;bottom:-6px;width:1px;background:var(--line)}
.vg-step[data-step-state="done"]:not(:last-child)::after{background:linear-gradient(rgba(226,181,106,.7),rgba(226,181,106,.12))}
.vg-dot{flex:none;width:20px;height:20px;display:grid;place-items:center;margin-top:1px;color:var(--faint)}
.vg-step[data-step-state="running"] .vg-dot{color:var(--gold);filter:drop-shadow(0 0 8px rgba(226,181,106,.7))}
.vg-step[data-step-state="done"] .vg-dot{color:var(--gold)}
.vg-step[data-step-state="error"] .vg-dot{color:#f08a7a}
.vg-spin{animation:vgSpin 1.1s linear infinite}
.vg-step[data-step-state="running"] .vg-st{background:linear-gradient(90deg,var(--mist) 0%,var(--gold) 38%,#fff6e0 50%,var(--gold) 62%,var(--mist) 100%);background-size:220% 100%;-webkit-background-clip:text;background-clip:text;color:transparent;animation:vgShimmer 2.1s linear infinite}
.vg-step[data-step-state="done"]{color:var(--ivory)}
.vg-st{font-size:13px;color:var(--mist)}

/* a result: a sheet with a stat grid */
.vg-sheet{--tone:143,208,176;position:relative;margin:16px 0;padding:20px 20px 14px;border-radius:22px;border:1px solid var(--line);overflow:hidden;background:linear-gradient(180deg,rgba(255,255,255,.058),rgba(255,255,255,.016));box-shadow:0 24px 64px rgba(0,0,0,.42),inset 0 1px 0 rgba(255,255,255,.05)}
.vg-sheet[data-tone="warn"]{--tone:226,181,106}
.vg-sheet[data-tone="bad"]{--tone:240,138,122}
.vg-sheet::before{content:"";position:absolute;left:0;right:0;top:0;height:2px;background:linear-gradient(90deg,transparent,rgb(var(--tone)),transparent)}
.vg-sheet-top{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap}
.vg-tool{font-size:23px;line-height:1.15;color:var(--ivory)}
.vg-pill{display:inline-flex;align-items:center;gap:7px;padding:4px 11px 4px 9px;border-radius:999px;font-size:12.5px;color:rgb(var(--tone));background:rgba(var(--tone),.11);border:1px solid rgba(var(--tone),.3);white-space:nowrap}
.vg-pill::before{content:"";width:6px;height:6px;border-radius:50%;background:rgb(var(--tone));box-shadow:0 0 8px rgb(var(--tone))}
.vg-place{font-size:13.5px;line-height:1.5;color:var(--mist);margin:5px 0 14px}
.vg-headline{font-size:22px;line-height:1.36;color:var(--ivory);letter-spacing:-.003em}
.vg-note{font-size:13px;color:var(--mist);margin-top:6px}
.vg-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin:18px -20px 0;border-top:1px solid var(--line);background:rgba(8,12,24,.5)}
.vg-stat{padding:13px 20px 12px;box-shadow:inset -1px -1px 0 var(--line)}
.vg-stat-l{font-size:12.5px;line-height:1.35;color:var(--mist)}
.vg-stat-v{margin-top:3px;font-size:27px;line-height:1.1;color:var(--ivory);font-variant-numeric:tabular-nums lining-nums;white-space:nowrap}
.vg-stat-v small{font-size:13px;color:var(--mist);margin-left:3px;font-family:'DM Sans',system-ui,sans-serif !important}
.vg-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px;align-items:center}
.vg-notes{margin-top:10px;padding:14px 16px;border-radius:14px;background:rgba(5,8,18,.6);border:1px solid var(--line);font-size:13.5px;line-height:1.6;color:var(--mist);animation:vgFade .22s ease both}
.vg-notes ul{margin:8px 0 0;padding-left:18px}.vg-notes li{margin-top:4px}
.vg-notes b{color:var(--ivory);font-weight:600}

/* the closing summary */
.vg-summary{position:relative;margin-top:26px;padding-top:22px}
.vg-summary::before{content:"";position:absolute;left:0;right:0;top:0;height:1px;background:linear-gradient(90deg,transparent,rgba(226,181,106,.5),transparent)}
.vg-summary::after{content:"";position:absolute;left:50%;top:-4px;width:8px;height:8px;margin-left:-4px;transform:rotate(45deg);background:var(--ink);border:1px solid rgba(226,181,106,.7)}
.vg-sum{font-size:25px;line-height:1.3;color:var(--ivory);white-space:pre-wrap}
.vg-thinking{display:flex;align-items:center;gap:12px;margin:14px 0;font-size:14.5px;color:var(--mist)}
.vg-dots{display:inline-flex;gap:5px}.vg-dots i{width:6px;height:6px;border-radius:50%;background:var(--gold);animation:vgDot 1.2s ease-in-out infinite}
.vg-dots i:nth-child(2){animation-delay:.15s}.vg-dots i:nth-child(3){animation-delay:.3s}

/* the composer: glass, floats over the conversation */
.vg-dock{position:relative;z-index:2;flex:none;padding:10px 14px calc(12px + env(safe-area-inset-bottom,0px))}
.vg-dock::before{content:"";position:absolute;left:0;right:0;top:-34px;height:34px;pointer-events:none;background:linear-gradient(to top,var(--ink),transparent)}
.vg-composer{max-width:760px;margin:0 auto;display:flex;align-items:flex-end;gap:8px;padding:7px 7px 7px 18px;border-radius:26px;background:var(--glass);-webkit-backdrop-filter:blur(20px) saturate(160%);backdrop-filter:blur(20px) saturate(160%);
  border:1px solid rgba(255,255,255,.1);box-shadow:0 20px 56px rgba(0,0,0,.55),inset 0 1px 0 rgba(255,255,255,.07);transition:border-color .25s,box-shadow .3s}
.vg-composer:focus-within{border-color:rgba(226,181,106,.6);box-shadow:0 20px 56px rgba(0,0,0,.55),0 0 0 4px rgba(226,181,106,.10),0 0 44px rgba(226,181,106,.14),inset 0 1px 0 rgba(255,255,255,.07)}
.vg-composer textarea{flex:1;min-width:0;resize:none;background:transparent;border:0;outline:0;color:var(--ivory);font-size:16px;line-height:1.45;padding:10px 0;max-height:140px}
.vg-composer textarea:focus-visible{outline:0}
.vg-composer textarea::placeholder{color:var(--faint)}
.vg-send{flex:none;width:44px;height:44px;border-radius:50%;border:0;display:grid;place-items:center;cursor:pointer;color:#1a1204;background:linear-gradient(145deg,#f3d595,#dba650 55%,#b07a2c);box-shadow:0 8px 22px rgba(226,181,106,.38),inset 0 1px 0 rgba(255,255,255,.55);transition:transform .15s,box-shadow .25s,background .25s,color .25s}
.vg-send:hover:not(:disabled){transform:translateY(-1px);box-shadow:0 12px 28px rgba(226,181,106,.48),inset 0 1px 0 rgba(255,255,255,.55)}
.vg-send:active:not(:disabled){transform:scale(.93)}
.vg-send:disabled{cursor:default;background:rgba(255,255,255,.06);color:var(--faint);box-shadow:none}
.vg-legal{max-width:760px;margin:9px auto 0;text-align:center;font-size:12px;color:var(--faint);line-height:1.4}

/* the launcher on the terminal */
.vg-launch{transition:transform .2s,box-shadow .3s}
.vg-launch:hover{transform:translateX(-50%) scale(1.07) !important}
.vg-launch:active{transform:translateX(-50%) scale(.95) !important}
.vg-launch::before{content:"";position:absolute;inset:-4px;border-radius:50%;pointer-events:none;background:conic-gradient(from 0deg,transparent 0 66%,rgba(246,220,164,.95) 84%,transparent 100%);
  -webkit-mask:radial-gradient(farthest-side,transparent calc(100% - 2px),#000 calc(100% - 1.5px));mask:radial-gradient(farthest-side,transparent calc(100% - 2px),#000 calc(100% - 1.5px));animation:vgSpin 7s linear infinite}

@keyframes vgFade{from{opacity:0}to{opacity:1}}
@keyframes vgSpin{to{transform:rotate(360deg)}}
@keyframes vgLightIn{from{opacity:0;transform:scale(.2)}to{opacity:1;transform:scale(1)}}
@keyframes vgTwinkle{0%,100%{opacity:1}50%{opacity:.4}}
@keyframes vgShimmer{from{background-position:120% 0}to{background-position:-120% 0}}
@keyframes vgDot{0%,80%,100%{transform:translateY(0);opacity:.45}40%{transform:translateY(-5px);opacity:1}}
@keyframes vgDrift{from{transform:translate3d(0,0,0)}to{transform:translate3d(6vmax,4vmax,0)}}

@media (max-width:560px){
  .vg-suggest-grid{grid-template-columns:1fr}
  .vg-title{font-size:33px}
  .vg-globe{width:172px;height:172px}
  .vg-plan,.vg-sheet{padding-left:16px;padding-right:16px;border-radius:20px}
  .vg-stats{margin-left:-16px;margin-right:-16px}.vg-stat{padding-left:16px;padding-right:16px}
  .vg-headline{font-size:20px}.vg-sum{font-size:22px}
}
@media (prefers-reduced-motion:reduce){
  .vg *,.vg *::before,.vg *::after,.vg-bg::before,.vg-bg::after,.vg-launch::before{animation:none !important;transition:none !important}
  .vg-city{opacity:1 !important}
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

/** Step indicator on the run rail: hollow ring (waiting), turning arc (running), check (done), mark (failed), dash (stopped). */
export function StepDot({ state }) {
  if (state === 'running') {
    return (
      <svg className="vg-spin" width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="7" stroke="currentColor" strokeOpacity=".22" strokeWidth="2" /><path d="M10 3a7 7 0 0 1 7 7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
    );
  }
  if (state === 'done') return <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="8" fill="rgba(226,181,106,.14)" stroke="currentColor" strokeWidth="1.3" /><path d="M6.2 10.3l2.6 2.6 5-5.4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>;
  if (state === 'error') return <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="8" fill="rgba(240,138,122,.12)" stroke="currentColor" strokeWidth="1.3" /><path d="M10 6v5M10 13.6v.1" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>;
  if (state === 'cancelled') return <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="8" stroke="currentColor" strokeWidth="1.3" /><path d="M6.8 10h6.4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" /></svg>;
  return <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="7.5" stroke="currentColor" strokeWidth="1.3" strokeDasharray="2 3" /></svg>;
}

// City lights on the night side of the globe: [left %, top %, size px, delay ms]. Clustered like settled land, not scattered.
const CITIES = [[44, 30, 3, 0], [49, 34, 2, 180], [41, 37, 2, 360], [53, 41, 3, 90], [47, 45, 2, 540], [38, 49, 2, 270], [57, 49, 2, 450], [50, 53, 3, 630], [43, 58, 2, 720], [55, 60, 2, 810], [35, 40, 2, 900], [61, 38, 2, 990], [46, 66, 2, 1080], [52, 70, 2, 1170], [30, 54, 2, 1260], [64, 56, 2, 1350]];

/** The opening hero: a night-side globe with its lights coming on, a thin orbit and a satellite, and the Vayu mark in the middle. */
export function Hero() {
  return (
    <div className="vg-globe" data-agent-globe aria-hidden="true">
      <div className="vg-ring b"><i /></div>
      <div className="vg-disc">
        <svg viewBox="-50 -50 100 100" fill="none" stroke="rgb(156,195,230)" strokeWidth=".35">
          <circle r="49.5" /><ellipse rx="34" ry="49.5" /><ellipse rx="17" ry="49.5" /><path d="M0-49.5V49.5" />
          <ellipse cy="-30" rx="40" ry="6" /><ellipse cy="-10" rx="48" ry="8" /><ellipse cy="12" rx="48" ry="8" /><ellipse cy="32" rx="39" ry="6" />
        </svg>
        {CITIES.map(([x, y, sz, d], i) => <span key={i} className="vg-city" style={{ left: `${x}%`, top: `${y}%`, width: sz, height: sz, animationDelay: `${600 + d}ms, ${2200 + d}ms` }} />)}
      </div>
      <div className="vg-ring a"><i /></div>
      <img className="vg-mark" src="/logo.png" alt="" width="54" height="54" />
    </div>
  );
}
