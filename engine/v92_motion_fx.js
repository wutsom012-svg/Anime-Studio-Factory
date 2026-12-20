/* ============================================================================
 * V9.2 Step B: Motion FX Engine (Disney 12 Principles + Beat-Synced Shake
 *              + Comic Lightning & Hairline SVG Overlay + 2D Cutout Sprite Rig)
 * - Deterministic with GSAP timeline (HyperFrames CLI 100% compatible)
 * - ANIME mode: beat-synced camera shake, overshoot snap-zoom, comic lightning & speedlines
 * - DHARMA mode: gentle hairline gold frame + drifting warm golden dust motes
 * - NEVER shakes subtitles (uses independent CSS translate/rotate on visual layer only)
 * ============================================================================ */
(function () {
  if (window.__V92_MOTION_FX_LOADED__) return;
  window.__V92_MOTION_FX_LOADED__ = true;

  var BEAT_MAP = window.__BEAT_MAP__ || {
    category: "anime",
    bpm: 120,
    beats: [],
    strong_beats: [],
    energy_10hz: []
  };
  var MODE = String(BEAT_MAP.category || "anime").toLowerCase().indexOf("dharma") !== -1 ? "dharma" : "anime";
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
      if (arr[mid] <= t) {
        idx = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    return idx >= 0 ? (t - arr[idx]) : 999;
  }

  function getEnergyAt(t) {
    if (!ENERGY.length) return 0.45;
    var idx = Math.max(0, Math.min(ENERGY.length - 1, Math.floor(t * 10)));
    return ENERGY[idx] || 0.45;
  }

  function findVisualTargets() {
    var selectors = [
      "[data-v92-stage]",
      ".scene-bg",
      ".scene-img",
      ".scene-image",
      ".bg-layer",
      "#scene-stage",
      "#bg-stage",
      ".hf-scene img",
      "main img",
      "img"
    ];
    var found = [];
    for (var i = 0; i < selectors.length; i++) {
      var nodes = document.querySelectorAll(selectors[i]);
      if (nodes && nodes.length) {
        for (var j = 0; j < nodes.length; j++) {
          var el = nodes[j];
          if (el.closest && el.closest(".subtitle, .subtitles, .caption, .captions, #subtitle, #caption, [data-subtitle]")) {
            continue;
          }
          if (found.indexOf(el) === -1) found.push(el);
        }
        if (found.length) break;
      }
    }
    return found;
  }

  function createOverlay() {
    var existing = document.getElementById("v92-fx-overlay");
    if (existing) return existing;

    var ns = "http://www.w3.org/2000/svg";
    var wrap = document.createElement("div");
    wrap.id = "v92-fx-overlay";
    wrap.style.cssText =
      "position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:45;overflow:hidden;";

    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 1080 1920");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.style.cssText = "width:100%;height:100%;display:block;";

    if (MODE === "anime") {
      var speedG = document.createElementNS(ns, "g");
      speedG.id = "v92-speedlines";
      speedG.setAttribute("opacity", "0");
      var cx = 540, cy = 960;
      for (var k = 0; k < 44; k++) {
        var ang = (k / 44) * Math.PI * 2;
        var rIn = 480 + detRand(k + 1) * 260;
        var rOut = 1280;
        var line = document.createElementNS(ns, "line");
        line.setAttribute("x1", (cx + Math.cos(ang) * rIn).toFixed(1));
        line.setAttribute("y1", (cy + Math.sin(ang) * rIn).toFixed(1));
        line.setAttribute("x2", (cx + Math.cos(ang) * rOut).toFixed(1));
        line.setAttribute("y2", (cy + Math.sin(ang) * rOut).toFixed(1));
        line.setAttribute("stroke", k % 3 === 0 ? "#38bdf8" : "#ffffff");
        line.setAttribute("stroke-width", (1.6 + detRand(k + 9) * 3.0).toFixed(1));
        line.setAttribute("stroke-linecap", "round");
        speedG.appendChild(line);
      }
      svg.appendChild(speedG);

      var boltG = document.createElementNS(ns, "g");
      boltG.id = "v92-lightning";
      boltG.setAttribute("opacity", "0");
      var boltPaths = [
        "M 18 140 L 72 260 L 32 390 L 95 540 L 42 710",
        "M 1062 180 L 1005 320 L 1048 450 L 985 620 L 1038 790",
        "M 28 1180 L 88 1310 L 38 1450 L 96 1610 L 40 1760",
        "M 1052 1140 L 992 1280 L 1044 1420 L 984 1590 L 1042 1750",
        "M 180 22 L 340 68 L 490 26 L 670 72 L 880 28"
      ];
      for (var b = 0; b < boltPaths.length; b++) {
        var glow = document.createElementNS(ns, "path");
        glow.setAttribute("d", boltPaths[b]);
        glow.setAttribute("fill", "none");
        glow.setAttribute("stroke", b % 2 === 0 ? "#60a5fa" : "#facc15");
        glow.setAttribute("stroke-width", "12");
        glow.setAttribute("stroke-linejoin", "miter");
        glow.setAttribute("opacity", "0.55");
        boltG.appendChild(glow);
        var core = document.createElementNS(ns, "path");
        core.setAttribute("d", boltPaths[b]);
        core.setAttribute("fill", "none");
        core.setAttribute("stroke", "#ffffff");
        core.setAttribute("stroke-width", "4");
        core.setAttribute("stroke-linejoin", "miter");
        boltG.appendChild(core);
      }
      svg.appendChild(boltG);

      var flash = document.createElementNS(ns, "rect");
      flash.id = "v92-flash";
      flash.setAttribute("x", "0");
      flash.setAttribute("y", "0");
      flash.setAttribute("width", "1080");
      flash.setAttribute("height", "1920");
      flash.setAttribute("fill", "#ffffff");
      flash.setAttribute("opacity", "0");
      svg.appendChild(flash);
    } else {
      var frameG = document.createElementNS(ns, "g");
      frameG.id = "v92-dharma-frame";
      frameG.setAttribute("stroke", "#f5d08a");
      frameG.setAttribute("stroke-width", "2.5");
      frameG.setAttribute("fill", "none");
      frameG.setAttribute("opacity", "0.35");
      var corners = [
        "M 42 120 L 42 42 L 120 42",
        "M 960 42 L 1038 42 L 1038 120",
        "M 42 1800 L 42 1878 L 120 1878",
        "M 960 1878 L 1038 1878 L 1038 1800"
      ];
      for (var c = 0; c < corners.length; c++) {
        var cp = document.createElementNS(ns, "path");
        cp.setAttribute("d", corners[c]);
        frameG.appendChild(cp);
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

  function ensureStyle() {
    if (document.getElementById("v92-fx-style")) return;
    var st = document.createElement("style");
    st.id = "v92-fx-style";
    st.textContent =
      ".v92-cam-rig{transform-origin:center center;will-change:transform;}" +
      ".v92-sprite{transform-origin:50% 85%;will-change:transform;}";
    (document.head || document.documentElement).appendChild(st);
  }

  var rigEl = null;
  function getOrCreateRig() {
    if (rigEl && document.body && document.body.contains(rigEl)) return rigEl;
    var candidates = [
      document.getElementById("scene-layer"),
      document.getElementById("visual-stage"),
      document.getElementById("bg-container"),
      document.querySelector(".scene-layer"),
      document.querySelector(".visual-layer")
    ];
    for (var i = 0; i < candidates.length; i++) {
      if (candidates[i]) {
        rigEl = candidates[i];
        rigEl.classList.add("v92-cam-rig");
        return rigEl;
      }
    }
    return null;
  }

  function renderAt(tSec) {
    var t = Number(tSec) || 0;
    var overlay = createOverlay();
    if (!overlay) return;

    var dtStrong = timeSinceBeat(t, STRONG_BEATS);
    var dtBeat = timeSinceBeat(t, ALL_BEATS);
    var energy = getEnergyAt(t);

    if (MODE === "anime") {
      var shakeDur = 0.28;
      var dx = 0, dy = 0, rot = 0, punchScale = 1.0;
      if (dtStrong >= 0 && dtStrong < shakeDur) {
        var p = dtStrong / shakeDur;
        var decay = Math.exp(-p * 5.2);
        var amp = (9.0 + energy * 10.0) * decay;
        dx = Math.sin(dtStrong * 95.0) * amp;
        dy = Math.cos(dtStrong * 112.0) * amp * 0.72;
        rot = Math.sin(dtStrong * 82.0) * 1.15 * decay;
        punchScale = 1.0 + 0.045 * Math.sin(p * Math.PI) * decay;
      } else if (dtBeat >= 0 && dtBeat < 0.16) {
        var pb = dtBeat / 0.16;
        punchScale = 1.0 + 0.018 * Math.sin(pb * Math.PI);
      }

      var rig = getOrCreateRig();
      if (rig) {
        rig.style.translate = dx.toFixed(2) + "px " + dy.toFixed(2) + "px";
        rig.style.rotate = rot.toFixed(3) + "deg";
        rig.style.scale = punchScale.toFixed(4);
      } else {
        var targets = findVisualTargets();
        for (var i = 0; i < targets.length; i++) {
          targets[i].style.translate = dx.toFixed(2) + "px " + dy.toFixed(2) + "px";
          targets[i].style.rotate = rot.toFixed(3) + "deg";
        }
      }

      var speedG = document.getElementById("v92-speedlines");
      var boltG = document.getElementById("v92-lightning");
      var flash = document.getElementById("v92-flash");

      var impactAlpha = (dtStrong >= 0 && dtStrong < 0.24) ? Math.max(0, 1.0 - dtStrong / 0.24) : 0;
      if (speedG) {
        speedG.setAttribute("opacity", (impactAlpha * 0.58).toFixed(3));
        var rotDeg = ((Math.floor(t * 12) % 4) * 3.5 - 5.0).toFixed(1);
        speedG.setAttribute("transform", "rotate(" + rotDeg + " 540 960)");
      }
      if (boltG) {
        var flicker = impactAlpha > 0.22 && (Math.floor(t * 24) % 2 === 0) ? (impactAlpha * 0.92) : 0;
        boltG.setAttribute("opacity", flicker.toFixed(3));
      }
      if (flash) {
        var fAlpha = (dtStrong >= 0 && dtStrong < 0.09) ? ((1.0 - dtStrong / 0.09) * 0.16) : 0;
        flash.setAttribute("opacity", fAlpha.toFixed(3));
      }
    } else {
      var frameG = document.getElementById("v92-dharma-frame");
      if (frameG) {
        var fOp = 0.22 + 0.16 * Math.sin(t * 1.1) + energy * 0.08;
        frameG.setAttribute("opacity", Math.max(0.12, Math.min(0.45, fOp)).toFixed(3));
      }
      var motesG = document.getElementById("v92-dharma-motes");
      if (motesG) {
        var circles = motesG.children;
        for (var m = 0; m < circles.length; m++) {
          var s = m + 1;
          var xBase = detRand(s * 3.1) * 1080;
          var yBase = detRand(s * 7.7) * 1920;
          var speedY = 16 + detRand(s * 5.3) * 24;
          var cx = (xBase + Math.sin(t * 0.7 + s) * 28 + 1080) % 1080;
          var cy = (yBase - t * speedY + 19200) % 1920;
          circles[m].setAttribute("cx", cx.toFixed(1));
          circles[m].setAttribute("cy", cy.toFixed(1));
        }
      }
    }
  }

  window.V92Sprite = {
    squashStretch: function (el, tl, atTime) {
      if (!window.gsap || !el) return;
      var t0 = atTime || 0;
      tl.to(el, { scaleX: 1.16, scaleY: 0.84, duration: 0.10, ease: "power2.in" }, t0)
        .to(el, { scaleX: 0.90, scaleY: 1.14, duration: 0.14, ease: "back.out(2.2)" }, t0 + 0.10)
        .to(el, { scaleX: 1.0, scaleY: 1.0, duration: 0.16, ease: "elastic.out(1, 0.5)" }, t0 + 0.24);
    },
    whipEnter: function (el, tl, fromX, atTime) {
      if (!window.gsap || !el) return;
      var t0 = atTime || 0;
      tl.fromTo(
        el,
        { x: fromX || -600, opacity: 0, skewX: (fromX || -600) > 0 ? 12 : -12, scale: 0.92 },
        { x: 0, opacity: 1, skewX: 0, scale: 1.0, duration: 0.36, ease: "back.out(1.7)" },
        t0
      );
    },
    spinLaunch: function (el, tl, atTime) {
      if (!window.gsap || !el) return;
      var t0 = atTime || 0;
      tl.to(el, { y: -260, rotation: 720, scale: 0.72, duration: 0.55, ease: "power2.out" }, t0)
        .to(el, { x: 420, y: 120, rotation: 1080, scale: 0.85, duration: 0.45, ease: "power3.in" }, t0 + 0.55);
    },
    buildingShake: function (el, tl, atTime, dur) {
      if (!window.gsap || !el) return;
      var d = dur || 0.6;
      var steps = Math.max(4, Math.floor(d / 0.05));
      var t0 = atTime || 0;
      for (var i = 0; i < steps; i++) {
        var decay = 1 - i / steps;
        var sx = (i % 2 === 0 ? 1 : -1) * 14 * decay;
        var sy = (i % 3 === 0 ? -1 : 1) * 8 * decay;
        tl.to(el, { x: sx, y: sy, duration: 0.05, ease: "none" }, t0 + i * 0.05);
      }
      tl.to(el, { x: 0, y: 0, duration: 0.08, ease: "power2.out" }, t0 + steps * 0.05);
    }
  };

  function getTimelineSec() {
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
    ensureStyle();
    createOverlay();
    renderAt(0);
    if (window.gsap && window.gsap.ticker) {
      window.gsap.ticker.add(function () {
        renderAt(getTimelineSec());
      });
    } else {
      (function loop() {
        renderAt(getTimelineSec());
        requestAnimationFrame(loop);
      })();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
