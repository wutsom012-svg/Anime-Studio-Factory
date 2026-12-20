/* V9.2-H Motion FX Engine (Comic + Anime + Dharma — supports both file URLs & inline base64 data URIs) */
(function () {
  if (window.__V92_MOTION_FX_LOADED__) return;
  window.__V92_MOTION_FX_LOADED__ = true;

  var BEAT_MAP = window.__BEAT_MAP__ || { category: "anime", fx_mode: "anime", enabled: true, bpm: 120, beats: [], strong_beats: [], energy_10hz: [] };
  if (BEAT_MAP.enabled === false) return;

  var RAW_MODE = String(BEAT_MAP.fx_mode || BEAT_MAP.category || "anime").toLowerCase();
  var MODE = RAW_MODE.indexOf("comic") !== -1 ? "comic" : (RAW_MODE.indexOf("dharma") !== -1 ? "dharma" : "anime");
  var STRONG_BEATS = Array.isArray(BEAT_MAP.strong_beats) ? BEAT_MAP.strong_beats : [];
  var ALL_BEATS = Array.isArray(BEAT_MAP.beats) ? BEAT_MAP.beats : [];
  var ENERGY = Array.isArray(BEAT_MAP.energy_10hz) ? BEAT_MAP.energy_10hz : [];

  function detRand(seed) {
    var x = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
    return x - Math.floor(x);
  }
  function timeSinceBeat(t, arr) {
    if (!arr || !arr.length) return 999;
    var lo = 0, hi = arr.length - 1, idx = -1;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1;
      if (arr[mid] <= t) { idx = mid; lo = mid + 1; } else { hi = mid - 1; }
    }
    return idx >= 0 ? (t - arr[idx]) : 999;
  }
  function beatIndexAt(t, arr) {
    if (!arr || !arr.length) return -1;
    var lo = 0, hi = arr.length - 1, idx = -1;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1;
      if (arr[mid] <= t) { idx = mid; lo = mid + 1; } else { hi = mid - 1; }
    }
    return idx;
  }
  function getEnergyAt(t) {
    if (!ENERGY.length) return 0.5;
    var idx = Math.max(0, Math.min(ENERGY.length - 1, Math.floor(t * 10)));
    return ENERGY[idx] || 0.5;
  }
  function isSubtitleEl(el) {
    if (!el || !el.closest) return false;
    return Boolean(el.closest("#v92-karaoke-wrap, .subtitle, .subtitles, .caption, .captions, #subtitle, #caption, [data-subtitle]"));
  }
  function isCharacterEl(el) {
    if (!el) return false;
    if (el.className && String(el.className).indexOf("v92-sticker") !== -1) return false;
    var src = String((el.getAttribute && el.getAttribute("src")) || "").toLowerCase();
    var cls = String(el.className || "").toLowerCase();
    var id = String(el.id || "").toLowerCase();
    var pCls = el.parentElement ? String(el.parentElement.className || "").toLowerCase() + " " + String(el.parentElement.id || "").toLowerCase() : "";
    var hay = src.slice(0, 140) + " " + cls + " " + id + " " + pCls;
    if (hay.indexOf("characters") !== -1 || hay.indexOf("dharma_rigs") !== -1) return true;
    if (/(ton|friend|nen|dharma)(?:_step|_talk|_blink|_0)?\.png/.test(hay)) return true;
    if (/\b(char|character|actor|puppet|sprite|cutout|rig|left-actor|right-actor)\b/.test(cls + " " + id + " " + pCls)) return true;
    var r = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
    if (r && r.width > 60 && r.width < (window.innerWidth || 1080) * 0.72 && r.height > 80 && r.height < (window.innerHeight || 1920) * 0.65) {
      if (src.indexOf("data:image/png") === 0 || src.indexOf(".png") !== -1) return true;
    }
    return false;
  }

  function scanSceneElements() {
    var imgs = document.querySelectorAll("img");
    var chars = [], bgs = [];
    for (var i = 0; i < imgs.length; i++) {
      var el = imgs[i];
      if (isSubtitleEl(el)) continue;
      if (el.className && String(el.className).indexOf("v92-sticker") !== -1) continue;
      if (isCharacterEl(el)) chars.push(el);
      else bgs.push(el);
    }
    return { chars: chars, bgs: bgs };
  }

  function createOverlay() {
    var existing = document.getElementById("v92-fx-overlay");
    if (existing) return existing;
    var ns = "http://www.w3.org/2000/svg";
    var wrap = document.createElement("div");
    wrap.id = "v92-fx-overlay";
    wrap.style.cssText = "position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:45;overflow:hidden;";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 1080 1920");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.style.cssText = "width:100%;height:100%;display:block;";

    if (MODE === "anime" || MODE === "comic") {
      var speedG = document.createElementNS(ns, "g");
      speedG.id = "v92-speedlines";
      speedG.setAttribute("opacity", "0");
      var cx = 540, cy = 960, lineCount = MODE === "comic" ? 56 : 44;
      for (var k = 0; k < lineCount; k++) {
        var ang = (k / lineCount) * Math.PI * 2;
        var rIn = (MODE === "comic" ? 420 : 480) + detRand(k + 1) * 260;
        var line = document.createElementNS(ns, "line");
        line.setAttribute("x1", (cx + Math.cos(ang) * rIn).toFixed(1));
        line.setAttribute("y1", (cy + Math.sin(ang) * rIn).toFixed(1));
        line.setAttribute("x2", (cx + Math.cos(ang) * 1300).toFixed(1));
        line.setAttribute("y2", (cy + Math.sin(ang) * 1300).toFixed(1));
        var col = MODE === "comic" ? (k % 3 === 0 ? "#111827" : (k % 2 === 0 ? "#ffffff" : "#facc15")) : (k % 3 === 0 ? "#38bdf8" : "#ffffff");
        line.setAttribute("stroke", col);
        line.setAttribute("stroke-width", (1.8 + detRand(k + 9) * 3.4).toFixed(1));
        line.setAttribute("stroke-linecap", "round");
        speedG.appendChild(line);
      }
      svg.appendChild(speedG);

      var boltG = document.createElementNS(ns, "g");
      boltG.id = "v92-lightning";
      boltG.setAttribute("opacity", "0");
      var boltPaths = [
        "M 18 120 L 82 250 L 30 380 L 98 530 L 38 700 L 86 850",
        "M 1062 150 L 998 290 L 1052 430 L 982 600 L 1044 760 L 994 920",
        "M 24 1120 L 92 1260 L 34 1410 L 100 1580 L 36 1760",
        "M 1056 1090 L 988 1240 L 1048 1390 L 980 1560 L 1046 1750",
        "M 160 20 L 330 74 L 490 22 L 680 78 L 890 24",
        "M 180 1898 L 360 1842 L 540 1894 L 730 1840 L 900 1896"
      ];
      for (var b = 0; b < boltPaths.length; b++) {
        var glow = document.createElementNS(ns, "path");
        glow.setAttribute("d", boltPaths[b]);
        glow.setAttribute("fill", "none");
        glow.setAttribute("stroke", MODE === "comic" ? (b % 2 === 0 ? "#facc15" : "#38bdf8") : (b % 2 === 0 ? "#60a5fa" : "#facc15"));
        glow.setAttribute("stroke-width", MODE === "comic" ? "15" : "12");
        glow.setAttribute("opacity", "0.62");
        boltG.appendChild(glow);
        var core = document.createElementNS(ns, "path");
        core.setAttribute("d", boltPaths[b]);
        core.setAttribute("fill", "none");
        core.setAttribute("stroke", "#ffffff");
        core.setAttribute("stroke-width", MODE === "comic" ? "5" : "4");
        boltG.appendChild(core);
      }
      svg.appendChild(boltG);

      if (MODE === "comic") {
        var ring = document.createElementNS(ns, "circle");
        ring.id = "v92-shockwave";
        ring.setAttribute("cx", "540"); ring.setAttribute("cy", "960"); ring.setAttribute("r", "120");
        ring.setAttribute("fill", "none"); ring.setAttribute("stroke", "#ffffff"); ring.setAttribute("stroke-width", "10"); ring.setAttribute("opacity", "0");
        svg.appendChild(ring);
      }
      var flash = document.createElementNS(ns, "rect");
      flash.id = "v92-flash";
      flash.setAttribute("x", "0"); flash.setAttribute("y", "0"); flash.setAttribute("width", "1080"); flash.setAttribute("height", "1920");
      flash.setAttribute("fill", "#ffffff"); flash.setAttribute("opacity", "0");
      svg.appendChild(flash);
    } else {
      var frameG = document.createElementNS(ns, "g");
      frameG.id = "v92-dharma-frame";
      frameG.setAttribute("stroke", "#f5d08a"); frameG.setAttribute("stroke-width", "2.5"); frameG.setAttribute("fill", "none"); frameG.setAttribute("opacity", "0.35");
      var corners = ["M 42 120 L 42 42 L 120 42", "M 960 42 L 1038 42 L 1038 120", "M 42 1800 L 42 1878 L 120 1878", "M 960 1878 L 1038 1878 L 1038 1800"];
      for (var c = 0; c < corners.length; c++) {
        var cp = document.createElementNS(ns, "path"); cp.setAttribute("d", corners[c]); frameG.appendChild(cp);
      }
      svg.appendChild(frameG);
      var motesG = document.createElementNS(ns, "g");
      motesG.id = "v92-dharma-motes";
      for (var m = 0; m < 18; m++) {
        var circ = document.createElementNS(ns, "circle");
        circ.setAttribute("r", (2.5 + detRand(m + 21) * 4.5).toFixed(1));
        circ.setAttribute("fill", "#fde68a");
        circ.setAttribute("opacity", (0.18 + detRand(m + 41) * 0.35).toFixed(2));
        motesG.appendChild(circ);
      }
      svg.appendChild(motesG);
    }
    wrap.appendChild(svg);
    if (document.body) document.body.appendChild(wrap);
    return wrap;
  }

  function renderAt(tSec) {
    var t = Number(tSec) || 0;
    if (!createOverlay()) return;
    var dtStrong = timeSinceBeat(t, STRONG_BEATS);
    var sIdx = beatIndexAt(t, STRONG_BEATS);
    var energy = getEnergyAt(t);
    var scanned = scanSceneElements();

    for (var i = 0; i < scanned.chars.length; i++) {
      var el = scanned.chars[i];
      el.style.transformOrigin = "50% 88%";
      if (MODE === "comic") {
        var hop = Math.abs(Math.sin(t * 7.2 + i * 1.4));
        var sqX = 1.0 + 0.06 * Math.cos(t * 7.2 + i * 1.4);
        var sqY = 1.0 - 0.06 * Math.cos(t * 7.2 + i * 1.4);
        var bobY = -hop * 14.0;
        var tilt = Math.sin(t * 4.5 + i * 2.1) * 4.2;
        if (dtStrong >= 0 && dtStrong < 0.38) {
          var p = dtStrong / 0.38, pop = Math.sin(p * Math.PI);
          if (sIdx >= 0 && (sIdx + i) % 4 === 0) {
            bobY -= pop * 52.0; tilt += (i % 2 === 0 ? 1 : -1) * (p * 360.0);
            sqX = 1.0 + 0.14 * pop; sqY = 1.0 - 0.10 * pop;
          } else {
            bobY -= pop * 22.0; sqX = 1.0 - 0.08 * pop; sqY = 1.0 + 0.12 * pop;
          }
        }
        el.style.translate = "0px " + bobY.toFixed(1) + "px";
        el.style.rotate = tilt.toFixed(2) + "deg";
        el.style.scale = sqX.toFixed(3) + " " + sqY.toFixed(3);
      } else if (MODE === "dharma") {
        var gBob = -Math.abs(Math.sin(t * 3.4 + i * 1.3)) * 7.0;
        var gTilt = Math.sin(t * 1.8 + i * 1.7) * 1.6;
        el.style.translate = "0px " + gBob.toFixed(1) + "px";
        el.style.rotate = gTilt.toFixed(2) + "deg";
      }
    }

    if (MODE === "anime" || MODE === "comic") {
      var shakeDur = MODE === "comic" ? 0.36 : 0.28;
      var dx = 0, dy = 0, rot = 0;
      if (dtStrong >= 0 && dtStrong < shakeDur) {
        var ps = dtStrong / shakeDur, decay = Math.exp(-ps * (MODE === "comic" ? 4.2 : 5.2));
        var amp = ((MODE === "comic" ? 15.0 : 9.0) + energy * 11.0) * decay;
        dx = Math.sin(dtStrong * 98.0) * amp;
        dy = Math.cos(dtStrong * 115.0) * amp * 0.74;
        rot = Math.sin(dtStrong * 84.0) * (MODE === "comic" ? 1.85 : 1.15) * decay;
      }
      for (var b = 0; b < scanned.bgs.length; b++) {
        scanned.bgs[b].style.translate = dx.toFixed(2) + "px " + dy.toFixed(2) + "px";
        scanned.bgs[b].style.rotate = rot.toFixed(3) + "deg";
      }
      var fxWin = MODE === "comic" ? 0.32 : 0.24;
      var impactAlpha = (dtStrong >= 0 && dtStrong < fxWin) ? Math.max(0, 1.0 - dtStrong / fxWin) : 0;
      var speedG = document.getElementById("v92-speedlines");
      var boltG = document.getElementById("v92-lightning");
      var flash = document.getElementById("v92-flash");
      var ring = document.getElementById("v92-shockwave");
      if (speedG) {
        speedG.setAttribute("opacity", (impactAlpha * (MODE === "comic" ? 0.74 : 0.58)).toFixed(3));
        speedG.setAttribute("transform", "rotate(" + (((Math.floor(t * 12) % 4) * 3.5 - 5.0).toFixed(1)) + " 540 960)");
      }
      if (boltG) boltG.setAttribute("opacity", (impactAlpha > 0.18 && (Math.floor(t * 24) % 2 === 0) ? (impactAlpha * 0.95) : 0).toFixed(3));
      if (ring) {
        var rP = (dtStrong >= 0 && dtStrong < 0.30) ? (dtStrong / 0.30) : -1;
        if (rP >= 0) { ring.setAttribute("r", (140 + rP * 760).toFixed(1)); ring.setAttribute("opacity", ((1 - rP) * 0.62).toFixed(3)); }
        else ring.setAttribute("opacity", "0");
      }
      if (flash) flash.setAttribute("opacity", ((dtStrong >= 0 && dtStrong < 0.09) ? ((1.0 - dtStrong / 0.09) * (MODE === "comic" ? 0.22 : 0.16)) : 0).toFixed(3));
    } else {
      var frameG = document.getElementById("v92-dharma-frame");
      if (frameG) frameG.setAttribute("opacity", Math.max(0.12, Math.min(0.45, 0.22 + 0.16 * Math.sin(t * 1.1) + energy * 0.08)).toFixed(3));
      var motesG = document.getElementById("v92-dharma-motes");
      if (motesG) {
        for (var m = 0; m < motesG.children.length; m++) {
          var s = m + 1;
          motesG.children[m].setAttribute("cx", (((detRand(s * 3.1) * 1080) + Math.sin(t * 0.7 + s) * 28 + 1080) % 1080).toFixed(1));
          motesG.children[m].setAttribute("cy", (((detRand(s * 7.7) * 1920) - t * (16 + detRand(s * 5.3) * 24) + 19200) % 1920).toFixed(1));
        }
      }
    }
  }

  function getT() {
    if (typeof window.__HF_TIME__ === "number") return window.__HF_TIME__;
    if (window.gsap && window.gsap.globalTimeline) {
      var gt = window.gsap.globalTimeline.time();
      if (typeof gt === "number" && gt >= 0) return gt;
    }
    if (window.__V92_T0__ == null) window.__V92_T0__ = performance.now();
    return (performance.now() - window.__V92_T0__) / 1000;
  }
  window.__V92_RENDER_AT__ = renderAt;
  function boot() {
    createOverlay(); renderAt(0);
    if (window.gsap && window.gsap.ticker) window.gsap.ticker.add(function () { renderAt(getT()); });
    else (function loop() { renderAt(getT()); requestAnimationFrame(loop); })();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
