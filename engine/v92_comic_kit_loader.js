/* V9.2-H Comic Kit Loader (GitHub SVG Stickers + Deterministic Danmaku) */
(function () {
  if (window.__V92_COMIC_KIT_LOADED__) return;
  window.__V92_COMIC_KIT_LOADED__ = true;
  var KIT = window.__V92_COMIC_KIT__, BEAT_MAP = window.__BEAT_MAP__ || {};
  if (!KIT || KIT.enabled === false) return;
  var FX_MODE = String(KIT.fx_mode || BEAT_MAP.fx_mode || "comic").toLowerCase();
  if (FX_MODE.indexOf("comic") === -1) return;
  var STICKERS = KIT.stickers || {};
  var DANMAKU_LINES = Array.isArray(KIT.danmaku) && KIT.danmaku.length ? KIT.danmaku : [
    "เดี๋ยว!! ตึกสั่นเลยเหรอ!?", "55555 เกินไปแล้ววว", "อ้าว จริงดิพี่ต้น!!",
    "จังหวะนี้คือพีคจัด", "ใจเย็นก่อนเพื่อน!!", "โดนเต็มๆ ดอกนี้!!"
  ];
  var STRONG_BEATS = Array.isArray(BEAT_MAP.strong_beats) ? BEAT_MAP.strong_beats : [];
  function detRand(s) { var x = Math.sin(s * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); }
  function timeSinceBeat(t, arr) {
    if (!arr || !arr.length) return 999;
    var lo = 0, hi = arr.length - 1, idx = -1;
    while (lo <= hi) { var mid = (lo + hi) >> 1; if (arr[mid] <= t) { idx = mid; lo = mid + 1; } else hi = mid - 1; }
    return idx >= 0 ? (t - arr[idx]) : 999;
  }
  function beatIdx(t, arr) {
    if (!arr || !arr.length) return -1;
    var lo = 0, hi = arr.length - 1, idx = -1;
    while (lo <= hi) { var mid = (lo + hi) >> 1; if (arr[mid] <= t) { idx = mid; lo = mid + 1; } else hi = mid - 1; }
    return idx;
  }
  var stageEl = null, dmLayerEl = null, angerEl = null, impactEl = null, shoutEl = null, dashEl = null, dmNodes = [];
  function ensureDOM() {
    if (stageEl && document.body && document.body.contains(stageEl)) return;
    if (!document.body) return;
    if (!document.getElementById("v92-comic-kit-style")) {
      var st = document.createElement("style"); st.id = "v92-comic-kit-style";
      st.textContent = "#v92-comic-stage{position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:52;overflow:hidden;}" +
        ".v92-sticker{position:absolute;pointer-events:none;transform-origin:center center;filter:drop-shadow(0 6px 12px rgba(0,0,0,0.45));opacity:0;}" +
        "#v92-danmaku-layer{position:fixed;left:0;top:15%;width:100%;height:42%;pointer-events:none;z-index:55;overflow:hidden;}" +
        ".v92-dm-item{position:absolute;white-space:nowrap;font-family:'Prompt','Kanit','Sarabun',sans-serif;font-size:36px;font-weight:800;color:#fff;text-shadow:-3px -3px 0 #000,3px -3px 0 #000,-3px 3px 0 #000,3px 3px 0 #000;}";
      (document.head || document.documentElement).appendChild(st);
    }
    stageEl = document.createElement("div"); stageEl.id = "v92-comic-stage"; document.body.appendChild(stageEl);
    function mk(k, sz) {
      if (!STICKERS[k]) return null;
      var im = document.createElement("img"); im.src = STICKERS[k]; im.className = "v92-sticker";
      im.style.width = sz + "px"; im.style.height = sz + "px"; stageEl.appendChild(im); return im;
    }
    angerEl = mk("anger", 120); impactEl = mk("collision", 230); shoutEl = mk("shout", 180); dashEl = mk("dash", 200);
    dmLayerEl = document.createElement("div"); dmLayerEl.id = "v92-danmaku-layer"; document.body.appendChild(dmLayerEl);
    dmNodes = [];
    for (var i = 0; i < DANMAKU_LINES.length; i++) {
      var d = document.createElement("div"); d.className = "v92-dm-item"; d.textContent = DANMAKU_LINES[i];
      d.style.top = ((i % 5) * 19 + 4) + "%";
      if (i % 3 === 1) d.style.color = "#fde047";
      if (i % 4 === 2) d.style.color = "#7dd3fc";
      dmLayerEl.appendChild(d);
      dmNodes.push({ el: d, startSec: 1.8 + i * 2.9, durSec: 4.8 + detRand(i + 7) * 1.4, repeatEvery: Math.max(16.0, DANMAKU_LINES.length * 3.0) });
    }
  }
  function renderAt(tSec) {
    var t = Number(tSec) || 0; ensureDOM(); if (!stageEl) return;
    var dtS = timeSinceBeat(t, STRONG_BEATS), sIdx = beatIdx(t, STRONG_BEATS);
    if (angerEl) {
      var showA = (dtS >= 0 && dtS < 1.2) || (Math.floor(t / 3.5) % 2 === 1);
      angerEl.style.opacity = showA ? "0.95" : "0";
      if (showA) {
        angerEl.style.left = "66%"; angerEl.style.top = "44%";
        angerEl.style.transform = "scale(" + (1.0 + 0.16 * Math.abs(Math.sin(t * 14))).toFixed(3) + ") rotate(" + (Math.sin(t * 10) * 8).toFixed(1) + "deg)";
      }
    }
    if (impactEl) {
      if (dtS >= 0 && dtS < 0.34) {
        var p = dtS / 0.34;
        impactEl.style.left = (15 + detRand((sIdx + 1) * 5.7) * 60).toFixed(1) + "%";
        impactEl.style.top = (25 + detRand((sIdx + 1) * 9.3) * 35).toFixed(1) + "%";
        impactEl.style.opacity = (1.0 - p * 0.85).toFixed(3);
        impactEl.style.transform = "scale(" + (0.55 + Math.sin(p * Math.PI) * 0.95).toFixed(3) + ")";
      } else impactEl.style.opacity = "0";
    }
    if (shoutEl) {
      if (dtS >= 0 && dtS < 0.55 && sIdx >= 0 && sIdx % 2 === 1) {
        var ps = dtS / 0.55;
        shoutEl.style.left = (sIdx % 4 === 1) ? "72%" : "8%"; shoutEl.style.top = "22%";
        shoutEl.style.opacity = (1.0 - ps * 0.75).toFixed(3);
      } else shoutEl.style.opacity = "0";
    }
    if (dashEl) {
      if (dtS >= 0 && dtS < 0.32 && sIdx >= 0 && sIdx % 3 === 0) {
        var pd = dtS / 0.32;
        dashEl.style.left = (12 + pd * 55).toFixed(1) + "%"; dashEl.style.top = "48%";
        dashEl.style.opacity = ((1.0 - pd) * 0.9).toFixed(3);
      } else dashEl.style.opacity = "0";
    }
    var vw = window.innerWidth || 1080;
    for (var j = 0; j < dmNodes.length; j++) {
      var dn = dmNodes[j];
      if (t < dn.startSec) { dn.el.style.opacity = "0"; continue; }
      var cyc = (t - dn.startSec) % dn.repeatEvery;
      if (cyc >= 0 && cyc <= dn.durSec) {
        var pr = cyc / dn.durSec;
        dn.el.style.opacity = "0.92";
        dn.el.style.transform = "translate3d(" + (vw + 60 - pr * (vw + 900)).toFixed(1) + "px, 0, 0)";
      } else dn.el.style.opacity = "0";
    }
  }
  function getT() {
    if (typeof window.__HF_TIME__ === "number") return window.__HF_TIME__;
    if (window.gsap && window.gsap.globalTimeline) { var gt = window.gsap.globalTimeline.time(); if (typeof gt === "number" && gt >= 0) return gt; }
    if (window.__V92_CKT0__ == null) window.__V92_CKT0__ = performance.now();
    return (performance.now() - window.__V92_CKT0__) / 1000;
  }
  window.__V92_COMIC_KIT_AT__ = renderAt;
  function boot() {
    ensureDOM(); renderAt(0);
    if (window.gsap && window.gsap.ticker) window.gsap.ticker.add(function () { renderAt(getT()); });
    else (function loop() { renderAt(getT()); requestAnimationFrame(loop); })();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
