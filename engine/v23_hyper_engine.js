// V23/V25 Deterministic HyperFrames Engine (2.5D Layered + ECU Prop + Magic FX + 8-Bit + Flat-Vector)
(function(global) {
  "use strict";

  global.__EPISODE_MODULES__ = global.__EPISODE_MODULES__ || [];
  global.RIG_REGISTRY = global.RIG_REGISTRY || {};
  global.registerEpisodeModule = function(mod) {
    if (mod) global.__EPISODE_MODULES__.push(mod);
  };

  const BASE_CHAR_VAULT = {
    "ตัวเอก (Protagonist)": {
      name: "ตัวเอก (Protagonist)", role: "ตัวละครหลัก", alias: "ตัวเอก, พระเอก, นางเอก",
      hair: "#1e3a8a", hairHi: "#60a5fa", skin: "#ffedd5", skinShade: "#fdba74",
      eye: "#2563eb", armor: "#1e293b", trim: "#f59e0b", cape: "#0f172a", capeInner: "#1d4ed8",
      gemColor: "#38bdf8", outfitStyle: "royal_mage", hairStyle: "spiky_short",
      faceShape: "sharp_hero", hatStyle: "none", accessory: "mana_brooch_chain", longHair: false, shoulderArmor: true,
      canvasCode: ""
    },
    "คู่สนทนา / พันธมิตร (Ally)": {
      name: "คู่สนทนา / พันธมิตร (Ally)", role: "พันธมิตร", alias: "เพื่อน, พันธมิตร, คู่หู",
      hair: "#7c2d12", hairHi: "#ea580c", skin: "#ffedd5", skinShade: "#fdba74",
      eye: "#059669", armor: "#334155", trim: "#eab308", cape: "#064e3b", capeInner: "#10b981",
      gemColor: "#34d399", outfitStyle: "knight_plate", hairStyle: "swept_short",
      faceShape: "stoic_jaw", hatStyle: "none", accessory: "knight_crest", longHair: false, shoulderArmor: true,
      canvasCode: ""
    },
    "ตัวละครหญิงหลัก (Heroine)": {
      name: "ตัวละครหญิงหลัก (Heroine)", role: "ตัวละครหญิงหลัก", alias: "นางเอก, หญิงสาว",
      hair: "#991b1b", hairHi: "#f87171", skin: "#fff1f2", skinShade: "#fecdd3",
      eye: "#d97706", armor: "#f8fafc", trim: "#dc2626", cape: "#7f1d1d", capeInner: "#f59e0b",
      gemColor: "#f43f5e", outfitStyle: "noble_dress", hairStyle: "long_flowing",
      faceShape: "soft_noble", hatStyle: "tiara_ruby", accessory: "tiara_ruby", longHair: true, shoulderArmor: false,
      canvasCode: ""
    },
    "คู่ปรับ / ศัตรู (Antagonist)": {
      name: "คู่ปรับ / ศัตรู (Antagonist)", role: "ศัตรู", alias: "ศัตรู, คู่ต่อสู้, ตัวร้าย, พวกมัน",
      hair: "#27272a", hairHi: "#52525b", skin: "#fed7aa", skinShade: "#fb923c",
      eye: "#dc2626", armor: "#3f3f46", trim: "#a1a1aa", cape: "#18181b", capeInner: "#7f1d1d",
      gemColor: "#ef4444", outfitStyle: "knight_plate", hairStyle: "slicked_back",
      faceShape: "bulky_thug", hatStyle: "none", accessory: "knight_crest", longHair: false, shoulderArmor: true,
      canvasCode: ""
    }
  };

  const BASE_LOCATION_VAULT = {
    "courtyard_day_2d": { key: "courtyard_day_2d", baseArch: "courtyard_day_2d", skyTop: "#1e3a8a", skyBottom: "#93c5fd", groundTop: "#4d7c0f", groundBottom: "#1a2e05" },
    "wooden_hall_2d": { key: "wooden_hall_2d", baseArch: "wooden_hall_2d", skyTop: "#291509", skyBottom: "#5c2e12", groundTop: "#78350f", groundBottom: "#3b1804" },
    "battlefield_forest": { key: "battlefield_forest", baseArch: "battlefield_forest", skyTop: "#042f2e", skyBottom: "#0f766e", groundTop: "#14532d", groundBottom: "#052e16" },
    "gothic_castle": { key: "gothic_castle", baseArch: "gothic_castle", skyTop: "#090d16", skyBottom: "#1e1b4b", groundTop: "#334155", groundBottom: "#0f172a" },
    "bedroom_castle_25d": { key: "bedroom_castle_25d", baseArch: "bedroom_castle_25d", skyTop: "#15133c", skyBottom: "#2e2968", groundTop: "#451a03", groundBottom: "#1c0a02" }
  };

  const compiledCharCodeCache = {};
  let retroOffscreenCanvas = null;

  function cleanPureName(rawStr) {
    return String(rawStr || "").replace(/\s*\([^)]*\)/g, "").trim();
  }

  function hashNameToStyleIndex(str, mod) {
    let h = 0;
    const s = String(str || "");
    for (let i = 0; i < s.length; i++) {
      h = ((h << 5) - h) + s.charCodeAt(i);
      h |= 0;
    }
    return Math.abs(h) % mod;
  }

  function darkenHex(hex, factor) {
    if (factor === undefined) factor = 0.62;
    const c = String(hex || "#1e293b").replace("#", "");
    if (c.length !== 6) return "#0f172a";
    const r = Math.max(0, Math.min(255, Math.round(parseInt(c.slice(0, 2), 16) * factor)));
    const g = Math.max(0, Math.min(255, Math.round(parseInt(c.slice(2, 4), 16) * factor)));
    const b = Math.max(0, Math.min(255, Math.round(parseInt(c.slice(4, 6), 16) * factor)));
    return "#" + [r, g, b].map(x => x.toString(16).padStart(2, "0")).join("");
  }

  function lightenHex(hex, factor) {
    if (factor === undefined) factor = 1.35;
    const c = String(hex || "#3b82f6").replace("#", "");
    if (c.length !== 6) return "#93c5fd";
    const r = Math.max(0, Math.min(255, Math.round(parseInt(c.slice(0, 2), 16) * factor)));
    const g = Math.max(0, Math.min(255, Math.round(parseInt(c.slice(2, 4), 16) * factor)));
    const b = Math.max(0, Math.min(255, Math.round(parseInt(c.slice(4, 6), 16) * factor)));
    return "#" + [r, g, b].map(x => x.toString(16).padStart(2, "0")).join("");
  }

  function easeInOutCubic(t) {
    const x = Math.min(1, Math.max(0, t));
    return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
  }

  const RemotionMotion = {
    interpolate(frame, inputRange, outputRange, opts) {
      opts = opts || {};
      let progress = (frame - inputRange[0]) / ((inputRange[1] - inputRange[0]) || 1);
      if (opts.clamp) progress = Math.min(1, Math.max(0, progress));
      if (opts.easing === "easeOut") progress = 1 - Math.pow(1 - progress, 3);
      else if (opts.easing === "easeInOut") progress = easeInOutCubic(progress);
      return outputRange[0] + progress * (outputRange[1] - outputRange[0]);
    },
    spring(cfg) {
      const t = Math.max(0, (cfg.frame || 0) / (cfg.fps || 30));
      const damping = cfg.damping || 12, stiffness = cfg.stiffness || 140, mass = cfg.mass || 1;
      const w0 = Math.sqrt(stiffness / mass);
      const zeta = damping / (2 * Math.sqrt(stiffness * mass));
      if (zeta < 1) {
        const wd = w0 * Math.sqrt(1 - zeta * zeta);
        return 1 - Math.exp(-zeta * w0 * t) * (Math.cos(wd * t) + (zeta * w0 / wd) * Math.sin(wd * t));
      }
      return 1 - Math.exp(-w0 * t) * (1 + w0 * t);
    }
  };

  function normalizeCharProfile(raw) {
    const def = BASE_CHAR_VAULT["ตัวเอก (Protagonist)"];
    if (!raw) return def;
    const pureN = cleanPureName(raw.name || "ตัวละคร");
    const seedIdx = hashNameToStyleIndex(pureN, 7);
    const autoFaces = ["sharp_hero", "soft_noble", "stoic_jaw", "mature_noble", "bulky_thug"];
    const autoHairs = ["spiky_short", "long_flowing", "swept_short", "slicked_back", "twin_drills", "ponytail_warrior"];
    const autoHats = ["none", "none", "visor_circlet", "tiara_ruby", "royal_crown", "wizard_hat", "monocle_noble"];
    return {
      name: pureN,
      role: raw.role || "ตัวละคร",
      alias: raw.alias || "",
      hair: raw.hair || raw.hairColor || "#1e293b",
      hairHi: raw.hairHi || raw.hairHighlight || "#64748b",
      skin: raw.skin || raw.skinColor || "#ffedd5",
      skinShade: raw.skinShade || "#fdba74",
      eye: raw.eye || raw.eyeColor || "#2563eb",
      armor: raw.armor || raw.robeColor || "#1e3a8a",
      trim: raw.trim || raw.beltColor || "#f59e0b",
      cape: raw.cape || raw.capeColor || "#0f172a",
      capeInner: raw.capeInner || "#334155",
      gemColor: raw.gemColor || "#38bdf8",
      outfitStyle: raw.outfitStyle || (raw.longHair ? "noble_dress" : "royal_mage"),
      hairStyle: raw.hairStyle || (raw.longHair ? "long_flowing" : autoHairs[seedIdx % autoHairs.length]),
      faceShape: raw.faceShape || (raw.longHair ? "soft_noble" : autoFaces[seedIdx % autoFaces.length]),
      hatStyle: raw.hatStyle || (raw.longHair ? "tiara_ruby" : autoHats[seedIdx % autoHats.length]),
      accessory: raw.accessory || (raw.longHair ? "tiara_ruby" : "mana_brooch_chain"),
      longHair: Boolean(raw.longHair),
      shoulderArmor: raw.shoulderArmor !== undefined ? Boolean(raw.shoulderArmor) : true,
      canvasCode: raw.canvasCode || ""
    };
  }

  function buildCharVaultFromData(data) {
    const merged = {};
    const sheetChars = Array.isArray(data.characters) ? data.characters.filter(c => c && c.name) : [];
    const customVault = (data.character_vault && typeof data.character_vault === "object") ? data.character_vault : {};

    const palettes = [
      { hair: "#1e3a8a", hairHi: "#60a5fa", eye: "#2563eb", armor: "#991b1b", cape: "#0f172a", capeInner: "#dc2626", trim: "#f59e0b", gemColor: "#38bdf8", outfitStyle: "royal_mage", hairStyle: "spiky_short", faceShape: "sharp_hero", hatStyle: "none" },
      { hair: "#991b1b", hairHi: "#f87171", eye: "#eab308", armor: "#f8fafc", cape: "#7f1d1d", capeInner: "#f59e0b", trim: "#dc2626", gemColor: "#ef4444", outfitStyle: "noble_dress", hairStyle: "long_flowing", faceShape: "soft_noble", hatStyle: "tiara_ruby" },
      { hair: "#064e3b", hairHi: "#34d399", eye: "#10b981", armor: "#1e293b", cape: "#022c22", capeInner: "#059669", trim: "#eab308", gemColor: "#10b981", outfitStyle: "knight_plate", hairStyle: "ponytail_warrior", faceShape: "stoic_jaw", hatStyle: "visor_circlet" },
      { hair: "#334155", hairHi: "#94a3b8", eye: "#1d4ed8", armor: "#1e1b4b", cape: "#312e81", capeInner: "#4338ca", trim: "#f59e0b", gemColor: "#f59e0b", outfitStyle: "duke_regalia", hairStyle: "slicked_back", faceShape: "mature_noble", hatStyle: "none" },
      { hair: "#7c2d12", hairHi: "#ea580c", eye: "#d97706", armor: "#1d4ed8", cape: "#0f172a", capeInner: "#1e40af", trim: "#f59e0b", gemColor: "#38bdf8", outfitStyle: "knight_plate", hairStyle: "swept_short", faceShape: "sharp_hero", hatStyle: "none" },
      { hair: "#4c1d95", hairHi: "#a855f7", eye: "#ec4899", armor: "#be185d", cape: "#1e1b4b", capeInner: "#701a75", trim: "#fde047", gemColor: "#f472b6", outfitStyle: "noble_dress", hairStyle: "twin_drills", faceShape: "soft_noble", hatStyle: "tiara_ruby" }
    ];

    Object.entries(customVault).forEach(([k, v]) => {
      const pureN = cleanPureName(k);
      merged[pureN] = normalizeCharProfile(Object.assign({ name: pureN }, v));
    });

    sheetChars.forEach((c, idx) => {
      const pureN = cleanPureName(c.name);
      if (merged[pureN]) return;
      const p = palettes[idx % palettes.length];
      const isFem = String(c.gender || "").includes("หญิง") || String(c.traits || "").includes("ผมยาว") || String(c.traits || "").includes("หญิง");
      merged[pureN] = normalizeCharProfile(Object.assign({
        name: pureN, role: c.role || "ตัวละคร", alias: c.alias || "", longHair: isFem, shoulderArmor: !isFem
      }, p, isFem ? { outfitStyle: "noble_dress", hairStyle: "long_flowing", faceShape: "soft_noble" } : {}));
    });

    Object.entries(BASE_CHAR_VAULT).forEach(([k, v]) => {
      if (!merged[k]) merged[k] = normalizeCharProfile(v);
    });
    return merged;
  }

  function resolveCharacterProfile(queryName, vault) {
    const allList = Object.values(vault);
    const fallbackFirst = allList[0] || normalizeCharProfile(BASE_CHAR_VAULT["ตัวเอก (Protagonist)"]);
    const rawQ = String(queryName || "").trim();
    if (!rawQ) return fallbackFirst;
    const pureQ = cleanPureName(rawQ);
    const qLower = pureQ.toLowerCase();
    if (vault[rawQ]) return vault[rawQ];
    if (vault[pureQ]) return vault[pureQ];
    for (const prof of allList) {
      if (String(prof.name || "").toLowerCase() === qLower) return prof;
    }
    for (const prof of allList) {
      const pFirst = String(prof.name || "").toLowerCase().split(/\s+/)[0];
      const qFirst = qLower.split(/\s+/)[0];
      if (pFirst.length >= 2 && pFirst === qFirst) return prof;
    }
    if (/ศัตรู|คู่ต่อสู้|ตัวร้าย|โจร|นักฆ่า|ทหารยาม|ลูกสมุน|ปีศาจ|มอนสเตอร์|อสูร|พวกมัน/.test(qLower)) {
      return Object.assign({}, vault["คู่ปรับ / ศัตรู (Antagonist)"] || fallbackFirst, { name: pureQ });
    }
    return fallbackFirst;
  }

  function resolveSceneSpeakerSide(sc) {
    if (!sc) return "left";
    const rawSpk = String(sc.speaker || "").trim().toLowerCase();
    if (rawSpk === "left" || rawSpk === "right" || rawSpk === "third" || rawSpk === "narrator") return rawSpk;
    const lName = cleanPureName(sc.leftChar || "").toLowerCase();
    const rName = cleanPureName(sc.rightChar || "").toLowerCase();
    if (rawSpk && rName && (rawSpk === rName || rName.includes(rawSpk))) return "right";
    if (rawSpk && lName && (rawSpk === lName || lName.includes(rawSpk))) return "left";
    if (sc.camCut === "close_up_right") return "right";
    return "left";
  }

  function hasMagicProjectileInScene(sc) {
    if (!sc) return false;
    if (sc.fxOverlay === "magic_projectile" || sc.puppetPose === "cast_shoot") return true;
    const txt = String(sc.dialogue || sc.narration || "") + " " + String(sc.topBanner || "");
    return /ยิงพลัง|ปล่อยพลัง|กระสุน|ลำแสง|บอลพลัง|ศร|คลื่นพลัง|ระเบิดพลัง/.test(txt);
  }

  function executeCharacterCustomCanvasCode(c, prof, tSec) {
    if (!prof || !prof.canvasCode || typeof prof.canvasCode !== "string") return;
    const codeStr = prof.canvasCode.trim();
    if (!codeStr) return;
    try {
      let fn = compiledCharCodeCache[codeStr];
      if (!fn) {
        fn = new Function("c", "tSec", "prof", codeStr);
        compiledCharCodeCache[codeStr] = fn;
      }
      c.save();
      fn(c, tSec, prof);
      c.restore();
    } catch (e) {}
  }

  function applyCameraCutPreset(sc) {
    const cut = sc.camCut || "establishing_wide";
    const isHeroProp = (cut === "ecu_hero_prop" || cut === "ECU_PROP");
    const isTopDown = (cut === "top_down_flatlay" || cut === "TOP_DOWN_90");
    const isSoloLeft = (cut === "solo_closeup" || cut === "close_up_left" || cut === "solo_center" || cut === "walk_journey" || cut === "ORBIT_HERO");
    const isSoloRight = (cut === "close_up_right");
    const isGroup = (cut === "group_boss");
    const isOverShoulder = (cut === "over_shoulder" || cut === "OTS_DIALOGUE");
    const isClash = (cut === "action_clash" || cut === "POV_IMPACT" || cut === "SPLIT_SCREEN");
    const isWide = (cut === "establishing_wide");
    const isDutch = (cut === "dutch_angle_tension");

    let cL = { x: 0.30, y: 0.67, scale: 1.12, visible: true };
    let cR = { x: 0.70, y: 0.67, scale: 1.08, visible: true };

    if (isHeroProp || isTopDown) {
      cL = { x: 0.25, y: 0.68, scale: 1.0, visible: false };
      cR = { x: 0.75, y: 0.68, scale: 1.0, visible: false };
    } else if (isWide) {
      cL = { x: 0.32, y: 0.69, scale: 0.96, visible: true };
      cR = { x: 0.68, y: 0.69, scale: 0.96, visible: true };
    } else if (isDutch) {
      cL = { x: 0.36, y: 0.68, scale: 1.22, visible: true };
      cR = { x: 0.68, y: 0.68, scale: 1.14, visible: true };
    } else if (cut === "solo_center" || cut === "walk_journey" || cut === "ORBIT_HERO") {
      cL = { x: hasMagicProjectileInScene(sc) ? 0.28 : 0.50, y: 0.68, scale: 1.24, visible: true };
      cR = { x: 0.75, y: 0.68, scale: 1.0, visible: false };
    } else if (isSoloLeft) {
      cL = { x: 0.50, y: 0.73, scale: 1.44, visible: true };
      cR = { x: 0.75, y: 0.68, scale: 1.0, visible: false };
    } else if (isSoloRight) {
      cL = { x: 0.25, y: 0.68, scale: 1.0, visible: false };
      cR = { x: 0.50, y: 0.73, scale: 1.44, visible: true };
    } else if (isOverShoulder) {
      cL = { x: 0.20, y: 0.84, scale: 1.58, visible: true };
      cR = { x: 0.64, y: 0.64, scale: 0.96, visible: true };
    } else if (isClash) {
      cL = { x: 0.34, y: 0.66, scale: 1.16, visible: true };
      cR = { x: 0.66, y: 0.66, scale: 1.16, visible: true };
    } else if (isGroup) {
      cL = { x: 0.24, y: 0.67, scale: 0.94, visible: true };
      cR = { x: 0.48, y: 0.67, scale: 0.94, visible: true };
    }

    return {
      sysWin: { x: 0.50, y: 0.23, scale: 1.0, visible: Boolean(sc.systemWindow) },
      charLeft: cL,
      charRight: cR,
      charThird: { x: 0.74, y: 0.67, scale: 0.94, visible: isGroup },
      magicAuraFx: { x: 0.50, y: 0.48, scale: 1.15, visible: (sc.fxOverlay === "magic_aura_behind" || isGroup || isHeroProp || isTopDown) }
    };
  }

  function drawLayered25DScene(c, W, H, locKey, locVault, tSec, parallaxPx) {
    const cfg = (locVault && locVault[locKey]) || BASE_LOCATION_VAULT[locKey] || BASE_LOCATION_VAULT["courtyard_day_2d"];
    const arch = cfg.baseArch || locKey;
    c.save();

    const skyGrad = c.createLinearGradient(0, 0, 0, H * 0.74);
    skyGrad.addColorStop(0, cfg.skyTop || "#1e1b4b");
    skyGrad.addColorStop(1, cfg.skyBottom || "#312e81");
    c.fillStyle = skyGrad;
    c.fillRect(0, 0, W, H * 0.74);

    const pFar = parallaxPx * 0.35, pMid = parallaxPx * 0.75, pNear = parallaxPx * 1.15;

    if (arch === "wooden_hall_2d") {
      c.fillStyle = "rgba(28, 14, 5, 0.45)";
      for (let x = -84; x < W + 84; x += 84) c.fillRect(x + (pFar * 0.4) % 84, 0, 38, H * 0.74);
      [0.20, 0.50, 0.80].forEach(wx => {
        const winX = W * wx - 55 + pFar, winY = H * 0.08, winW = 110, winH = H * 0.48;
        const gGrad = c.createLinearGradient(winX, winY, winX, winY + winH);
        gGrad.addColorStop(0, "#fef08a"); gGrad.addColorStop(0.5, "#f59e0b"); gGrad.addColorStop(1, "#78350f");
        c.fillStyle = gGrad;
        c.beginPath();
        if (c.roundRect) c.roundRect(winX, winY, winW, winH, [55, 55, 4, 4]); else c.rect(winX, winY, winW, winH);
        c.fill(); c.strokeStyle = "#291509"; c.lineWidth = 6; c.stroke();
        const ray = c.createLinearGradient(winX + 55, winY, winX - 60, H);
        ray.addColorStop(0, "rgba(254, 240, 138, 0.25)"); ray.addColorStop(1, "rgba(254, 240, 138, 0)");
        c.fillStyle = ray;
        c.beginPath(); c.moveTo(winX, winY + 30); c.lineTo(winX + winW, winY + 30); c.lineTo(winX + winW + 90, H); c.lineTo(winX - 90, H); c.closePath(); c.fill();
      });
      const fGrad = c.createLinearGradient(0, H * 0.74, 0, H);
      fGrad.addColorStop(0, cfg.groundTop || "#78350f"); fGrad.addColorStop(1, cfg.groundBottom || "#291509");
      c.fillStyle = fGrad; c.fillRect(0, H * 0.74, W, H * 0.26);
      const carpetGrad = c.createLinearGradient(0, H * 0.74, 0, H);
      carpetGrad.addColorStop(0, "#991b1b"); carpetGrad.addColorStop(1, "#450a0a");
      c.fillStyle = carpetGrad;
      c.beginPath(); c.moveTo(W * 0.36 + pMid * 0.3, H * 0.74); c.lineTo(W * 0.64 + pMid * 0.3, H * 0.74);
      c.lineTo(W * 0.84 + pNear, H); c.lineTo(W * 0.16 + pNear, H); c.closePath(); c.fill();
      c.strokeStyle = "#f59e0b"; c.lineWidth = 4; c.stroke();
    } else if (arch === "battlefield_forest") {
      c.fillStyle = "rgba(254, 249, 195, 0.92)"; c.shadowColor = "#fef08a"; c.shadowBlur = 24;
      c.beginPath(); c.arc(W * 0.78 + pFar * 0.5, H * 0.20, 44, 0, Math.PI * 2); c.fill(); c.shadowBlur = 0;
      c.fillStyle = "rgba(6, 40, 38, 0.78)";
      c.beginPath(); c.moveTo(-80, H * 0.74);
      for (let x = -80; x <= W + 120; x += 90) {
        c.lineTo(x + pFar, H * 0.32 + Math.sin(x * 0.015) * 45);
        c.lineTo(x + 45 + pFar, H * 0.58);
      }
      c.lineTo(W + 120, H * 0.74); c.closePath(); c.fill();
      [0.08, 0.23, 0.41, 0.62, 0.80, 0.94].forEach((tx, idx) => {
        const bx = ((W * tx + pMid + W * 2) % W), tw = 34 + (idx % 3) * 12;
        const tGrad = c.createLinearGradient(bx - tw / 2, 0, bx + tw / 2, 0);
        tGrad.addColorStop(0, "#052e16"); tGrad.addColorStop(0.35, "#1e3a2f"); tGrad.addColorStop(1, "#021810");
        c.fillStyle = tGrad; c.fillRect(bx - tw / 2, 0, tw, H * 0.74);
        c.fillStyle = idx % 2 === 0 ? "#064e3b" : "#065f46";
        c.beginPath(); c.arc(bx, H * 0.14 + (idx % 2) * 28, 82, 0, Math.PI * 2); c.fill();
      });
      const gGrad = c.createLinearGradient(0, H * 0.72, 0, H);
      gGrad.addColorStop(0, cfg.groundTop || "#14532d"); gGrad.addColorStop(1, cfg.groundBottom || "#052e16");
      c.fillStyle = gGrad; c.fillRect(0, H * 0.72, W, H * 0.28);
    } else if (arch === "bedroom_castle_25d") {
      c.fillStyle = "rgba(15, 23, 42, 0.35)";
      for (let x = 0; x < W; x += 68) c.fillRect(x + pFar * 0.4, 0, 30, H * 0.74);
      c.fillStyle = "#451a03"; c.fillRect(0, H * 0.67, W, H * 0.07);
      const winX = W * 0.62 + pFar, winY = H * 0.12, winW = 200, winH = 270;
      c.fillStyle = "#060913"; c.beginPath();
      if (c.roundRect) c.roundRect(winX, winY, winW, winH, [100, 100, 8, 8]); else c.rect(winX, winY, winW, winH);
      c.fill(); c.strokeStyle = "#1e293b"; c.lineWidth = 5; c.stroke();
      c.fillStyle = "#fef08a"; c.beginPath(); c.arc(winX + 130, winY + 75, 28, 0, Math.PI * 2); c.fill();
      c.fillStyle = "#7f1d1d"; c.fillRect(winX - 24, winY - 8, 42, winH + 22); c.fillRect(winX + winW - 18, winY - 8, 42, winH + 22);
      const fGrad = c.createLinearGradient(0, H * 0.74, 0, H);
      fGrad.addColorStop(0, cfg.groundTop || "#451a03"); fGrad.addColorStop(1, cfg.groundBottom || "#1c0a02");
      c.fillStyle = fGrad; c.fillRect(0, H * 0.74, W, H * 0.26);
    } else if (arch === "courtyard_day_2d") {
      const mtnGrad = c.createLinearGradient(0, H * 0.25, 0, H * 0.72);
      mtnGrad.addColorStop(0, "rgba(30, 58, 138, 0.55)"); mtnGrad.addColorStop(1, "rgba(15, 23, 42, 0.25)");
      c.fillStyle = mtnGrad;
      c.beginPath(); c.moveTo(-80, H * 0.72); c.lineTo(W * 0.22 + pFar, H * 0.26); c.lineTo(W * 0.48 + pFar, H * 0.52);
      c.lineTo(W * 0.78 + pFar, H * 0.22); c.lineTo(W + 80, H * 0.50); c.lineTo(W + 80, H * 0.72); c.closePath(); c.fill();
      c.fillStyle = "rgba(255, 255, 255, 0.28)";
      [0.18, 0.58, 0.85].forEach((cxRatio, ci) => {
        const cloudX = ((W * cxRatio + tSec * 12 + pFar) % (W + 200)) - 100;
        const cloudY = H * (0.14 + (ci % 2) * 0.08);
        c.beginPath(); c.arc(cloudX, cloudY, 34, 0, Math.PI * 2); c.arc(cloudX + 28, cloudY - 8, 42, 0, Math.PI * 2); c.arc(cloudX + 62, cloudY, 32, 0, Math.PI * 2); c.fill();
      });
      const gGrad = c.createLinearGradient(0, H * 0.72, 0, H);
      gGrad.addColorStop(0, cfg.groundTop || "#4d7c0f"); gGrad.addColorStop(1, cfg.groundBottom || "#1a2e05");
      c.fillStyle = gGrad; c.fillRect(0, H * 0.72, W, H * 0.28);
      c.fillStyle = "#64748b";
      c.beginPath(); c.moveTo(W * 0.34 + pMid * 0.4, H * 0.72); c.lineTo(W * 0.54 + pMid * 0.4, H * 0.72);
      c.lineTo(W * 0.76 + pNear, H); c.lineTo(W * 0.14 + pNear, H); c.closePath(); c.fill();
      const hW = W * 0.46, hH = H * 0.44, hX = W * 0.06 + pMid, hY = H * 0.72 - hH;
      const wGrad = c.createLinearGradient(hX, hY, hX + hW, hY + hH);
      wGrad.addColorStop(0, "#f8fafc"); wGrad.addColorStop(1, "#cbd5e1");
      c.fillStyle = wGrad; c.fillRect(hX, hY + 64, hW, hH - 64);
      c.strokeStyle = "#334155"; c.lineWidth = 3; c.strokeRect(hX, hY + 64, hW, hH - 64);
      const rGrad = c.createLinearGradient(hX, hY, hX, hY + 78);
      rGrad.addColorStop(0, "#1e3a8a"); rGrad.addColorStop(1, "#0f172a");
      c.fillStyle = rGrad;
      c.beginPath(); c.moveTo(hX - 28, hY + 76); c.lineTo(hX + 24, hY); c.lineTo(hX + hW + 22, hY); c.lineTo(hX + hW + 58, hY + 64); c.lineTo(hX + hW + 38, hY + 76); c.closePath(); c.fill();
      c.strokeStyle = "#f59e0b"; c.lineWidth = 2.5; c.stroke();
    } else {
      const fGrad = c.createLinearGradient(0, H * 0.74, 0, H);
      fGrad.addColorStop(0, cfg.groundTop || "#334155"); fGrad.addColorStop(1, cfg.groundBottom || "#0f172a");
      c.fillStyle = fGrad; c.fillRect(0, H * 0.74, W, H * 0.26);
      c.strokeStyle = "rgba(15, 23, 42, 0.55)"; c.lineWidth = 2;
      for (let i = -7; i <= 7; i++) {
        c.beginPath(); c.moveTo(W * 0.5 + i * 80 + pMid * 0.25, H * 0.74); c.lineTo(W * 0.5 + i * 240 + pNear, H); c.stroke();
      }
      for (let i = 0; i < 4; i++) {
        const px = W * (0.14 + i * 0.24) + pMid;
        const colGrad = c.createLinearGradient(px - 28, 0, px + 28, 0);
        colGrad.addColorStop(0, "#0f172a"); colGrad.addColorStop(0.35, "#475569"); colGrad.addColorStop(1, "#020617");
        c.fillStyle = colGrad; c.fillRect(px - 28, H * 0.06, 56, H * 0.68);
        const flicker = 48 + Math.sin(tSec * 14 + i) * 6;
        const glow = c.createRadialGradient(px, H * 0.34, 3, px, H * 0.34, flicker);
        glow.addColorStop(0, "rgba(253, 186, 116, 0.92)"); glow.addColorStop(1, "rgba(249, 115, 22, 0)");
        c.fillStyle = glow; c.beginPath(); c.arc(px, H * 0.34, flicker, 0, Math.PI * 2); c.fill();
      }
    }

    c.fillStyle = "rgba(255, 255, 255, 0.42)";
    for (let p = 0; p < 22; p++) {
      const px = ((p * 179 + tSec * 28) % W);
      const py = ((p * 103 - tSec * 18 + H * 2) % (H * 0.80));
      c.beginPath(); c.arc(px, py, 1.8 + (p % 3), 0, Math.PI * 2); c.fill();
    }
    c.restore();
  }

  function drawSharpAnimeCharacter(c, x, y, scale, rawProfile, cfg, tSec, shotProgress, talkSpeed) {
    c.save();
    const prof = normalizeCharProfile(rawProfile);
    const isLying = (cfg.pose === "lying_in_bed");
    const isStruggling = (cfg.pose === "hand_seal_struggle");
    const isKneeling = (cfg.pose === "kneel_shock");
    const isWalking = (cfg.pose === "walk_forward") || Boolean(cfg.autoWalking);
    const isDashAttack = (cfg.pose === "dash_attack");
    const isCastShoot = (cfg.pose === "cast_shoot");
    const shakeX = isStruggling ? Math.sin(tSec * 32) * 2.5 : 0;

    let moveX = 0;
    let bobY = isLying ? Math.sin(tSec * 2) * 1.5 : Math.sin(tSec * 3.8 + (cfg.seed || 0)) * 4.0;
    let bodyTilt = Math.sin(tSec * 2.2 + (cfg.seed || 0)) * 0.025;

    if (cfg.pose === "jump_escape") {
      moveX += (shotProgress - 0.3) * 200;
      bobY = -Math.sin(Math.min(1, shotProgress) * Math.PI) * 150;
    } else if (isDashAttack) {
      const dashEased = Math.min(1, shotProgress * 1.6);
      moveX += (cfg.flipX ? -1 : 1) * dashEased * 110;
      bobY = -Math.sin(dashEased * Math.PI) * 34;
      bodyTilt = (cfg.flipX ? -0.22 : 0.22);
    } else if (isCastShoot) {
      bodyTilt = (cfg.flipX ? 0.08 : -0.08);
      bobY = Math.sin(tSec * 12) * 2.5;
    } else if (isWalking) {
      bobY = Math.abs(Math.sin(tSec * 9)) * -9;
      bodyTilt = (cfg.flipX ? -0.07 : 0.07);
    } else if (isKneeling) {
      bobY = 38;
      bodyTilt = (cfg.flipX ? -0.14 : 0.14);
    }

    if (cfg.blurPx) c.filter = "blur(" + cfg.blurPx + "px) brightness(0.65)";

    c.translate(x + shakeX + moveX, y + bobY);
    if (isLying) c.rotate(-1.32);
    else if (bodyTilt) c.rotate(bodyTilt);
    if (cfg.flipX && !isLying) c.scale(-scale, scale);
    else c.scale(scale, scale);

    if (cfg.talking || cfg.isPrimary) {
      c.shadowColor = prof.gemColor || "#38bdf8";
      c.shadowBlur = 18;
    }

    c.lineWidth = 2.3; c.strokeStyle = "#09090b"; c.lineJoin = "round"; c.lineCap = "round";

    if (!isLying) {
      const shGrad = c.createRadialGradient(0, isKneeling ? 76 : 114, 4, 0, isKneeling ? 76 : 114, 58);
      shGrad.addColorStop(0, "rgba(2, 6, 23, 0.62)"); shGrad.addColorStop(1, "rgba(2, 6, 23, 0)");
      c.fillStyle = shGrad; c.beginPath(); c.ellipse(0, isKneeling ? 76 : 114, 58, 15, 0, 0, Math.PI * 2); c.fill();
    }

    if (prof.longHair || prof.hairStyle === "long_flowing" || prof.hairStyle === "twin_drills" || prof.hairStyle === "ponytail_warrior") {
      const bhGrad = c.createLinearGradient(-45, -155, 45, 48);
      bhGrad.addColorStop(0, prof.hairHi); bhGrad.addColorStop(0.25, prof.hair); bhGrad.addColorStop(1, darkenHex(prof.hair, 0.42));
      c.fillStyle = bhGrad;
      if (prof.hairStyle === "twin_drills") {
        const sway = Math.sin(tSec * 4) * 5;
        c.beginPath(); c.moveTo(-36, -128); c.quadraticCurveTo(-68 + sway, -70, -54 + sway, 32); c.quadraticCurveTo(-34, 15, -30, -85); c.closePath(); c.fill(); c.stroke();
        c.beginPath(); c.moveTo(36, -128); c.quadraticCurveTo(68 + sway, -70, 54 + sway, 32); c.quadraticCurveTo(34, 15, 30, -85); c.closePath(); c.fill(); c.stroke();
      } else if (prof.hairStyle === "ponytail_warrior") {
        const sway = Math.sin(tSec * 5) * 7;
        c.beginPath(); c.moveTo(-12, -135); c.quadraticCurveTo(-48 + sway, -95, -42 + sway, -15); c.lineTo(-22 + sway, -25); c.quadraticCurveTo(-24, -85, 0, -125); c.closePath(); c.fill(); c.stroke();
      } else {
        c.beginPath(); c.moveTo(-42, -142); c.quadraticCurveTo(-62, -45, -50, 48); c.lineTo(0, 38); c.lineTo(50, 48); c.quadraticCurveTo(62, -45, 42, -142); c.closePath(); c.fill(); c.stroke();
      }
    }

    const waveCape = Math.sin(tSec * (isDashAttack || isWalking || isCastShoot ? 9 : 3.2) + (cfg.seed || 0)) * (isDashAttack || isCastShoot ? 12 : 4);
    c.fillStyle = prof.capeInner || "#dc2626";
    c.beginPath(); c.moveTo(-42, -48); c.lineTo(42, -48); c.lineTo(58 + waveCape, 80); c.lineTo(-58 + waveCape, 80); c.closePath(); c.fill(); c.stroke();
    const capeGrad = c.createLinearGradient(-52, -48, 52, 72);
    capeGrad.addColorStop(0, lightenHex(prof.cape, 1.25)); capeGrad.addColorStop(0.35, prof.cape); capeGrad.addColorStop(1, "#020617");
    c.fillStyle = capeGrad;
    c.beginPath(); c.moveTo(-38, -50); c.lineTo(38, -50); c.lineTo(50 + waveCape, 74); c.lineTo(-50 + waveCape, 74); c.closePath(); c.fill(); c.stroke();
    c.shadowBlur = 0;

    const legRot = (cfg.pose === "jump_escape" || isDashAttack) ? 0.65 : (isWalking ? Math.sin(tSec * 12) * 0.44 : (isKneeling ? 1.15 : 0));
    [-15, 15].forEach((lx, idx) => {
      c.save(); c.translate(lx, 46); c.rotate(idx === 0 ? legRot : (isKneeling ? -0.4 : -legRot * 0.85));
      c.fillStyle = "#0f172a"; c.fillRect(-10, 0, 20, isKneeling ? 36 : 66); c.strokeRect(-10, 0, 20, isKneeling ? 36 : 66);
      if (!isKneeling) {
        const bg = c.createLinearGradient(-11, 38, 11, 38);
        bg.addColorStop(0, "#64748b"); bg.addColorStop(0.4, "#334155"); bg.addColorStop(1, "#0f172a");
        c.fillStyle = bg; c.fillRect(-11, 38, 22, 28); c.strokeRect(-11, 38, 22, 28);
        c.fillStyle = prof.trim; c.fillRect(-11, 38, 22, 4);
      }
      c.restore();
    });

    const armGrad = c.createLinearGradient(-40, -54, 42, 54);
    armGrad.addColorStop(0, lightenHex(prof.armor, 1.32)); armGrad.addColorStop(0.28, prof.armor); armGrad.addColorStop(0.72, prof.armor); armGrad.addColorStop(1, darkenHex(prof.armor, 0.45));
    c.fillStyle = armGrad;
    c.beginPath();
    if (prof.outfitStyle === "noble_dress") {
      c.moveTo(-34, -52); c.lineTo(34, -52); c.lineTo(24, 10); c.lineTo(52, 68); c.lineTo(-52, 68); c.lineTo(-24, 10);
    } else {
      c.moveTo(-36, -52); c.lineTo(36, -52); c.lineTo(28, 14); c.lineTo(38, 56); c.lineTo(-38, 56); c.lineTo(-28, 14);
    }
    c.closePath(); c.fill(); c.stroke();

    c.fillStyle = "#f8fafc"; c.beginPath(); c.moveTo(-17, -52); c.lineTo(0, -10); c.lineTo(17, -52); c.closePath(); c.fill(); c.stroke();
    c.strokeStyle = prof.trim; c.lineWidth = 2.8; c.beginPath(); c.moveTo(-22, -50); c.lineTo(-4, 10); c.moveTo(22, -50); c.lineTo(4, 10); c.stroke();
    c.strokeStyle = "#09090b"; c.lineWidth = 2.3;

    if (prof.shoulderArmor) {
      const pGradL = c.createLinearGradient(-50, -56, -18, -30);
      pGradL.addColorStop(0, "#ffffff"); pGradL.addColorStop(0.4, "#94a3b8"); pGradL.addColorStop(1, "#1e293b");
      c.fillStyle = pGradL; c.beginPath(); c.moveTo(-50, -32); c.quadraticCurveTo(-46, -58, -18, -52); c.lineTo(-22, -32); c.closePath(); c.fill(); c.stroke();
      const pGradR = c.createLinearGradient(18, -56, 50, -30);
      pGradR.addColorStop(0, "#cbd5e1"); pGradR.addColorStop(0.6, "#475569"); pGradR.addColorStop(1, "#0f172a");
      c.fillStyle = pGradR; c.beginPath(); c.moveTo(50, -32); c.quadraticCurveTo(46, -58, 18, -52); c.lineTo(22, -32); c.closePath(); c.fill(); c.stroke();
    }

    const gemCol = prof.gemColor || "#38bdf8";
    c.save(); c.translate(0, -28);
    c.fillStyle = "#f59e0b"; c.beginPath(); c.arc(0, 0, 9.5, 0, Math.PI * 2); c.fill(); c.stroke();
    const gemGrad = c.createRadialGradient(-2, -2, 1, 0, 0, 7);
    gemGrad.addColorStop(0, "#ffffff"); gemGrad.addColorStop(0.45, gemCol); gemGrad.addColorStop(1, darkenHex(gemCol, 0.45));
    c.fillStyle = gemGrad; c.beginPath(); c.moveTo(0, -7); c.lineTo(6, 0); c.lineTo(0, 7); c.lineTo(-6, 0); c.closePath(); c.fill(); c.stroke();
    c.restore();

    c.fillStyle = prof.trim; c.fillRect(-32, 10, 64, 11); c.strokeRect(-32, 10, 64, 11);
    c.fillStyle = "#fef08a"; c.fillRect(-9, 8, 18, 15); c.strokeRect(-9, 8, 18, 15);

    const baseSkin = (cfg.expression === "sweat_pale") ? "#e2e8f0" : prof.skin;
    const shadeSkin = (cfg.expression === "sweat_pale") ? "#94a3b8" : prof.skinShade;

    if (isCastShoot) {
      c.fillStyle = prof.armor; c.fillRect(-46, -44, 15, 44); c.strokeRect(-46, -44, 15, 44); c.fillRect(22, -44, 48, 15); c.strokeRect(22, -44, 48, 15);
      c.fillStyle = baseSkin; c.beginPath(); c.arc(-38, 4, 8, 0, Math.PI * 2); c.fill(); c.stroke(); c.beginPath(); c.arc(74, -36, 9, 0, Math.PI * 2); c.fill(); c.stroke();
    } else if (cfg.pose === "draw_sword" || isDashAttack) {
      c.fillStyle = prof.armor; c.fillRect(-48, -42, 15, 44); c.strokeRect(-48, -42, 15, 44); c.fillRect(24, -42, 34, 15); c.strokeRect(24, -42, 34, 15);
      c.save(); c.translate(58, -35); c.rotate((isDashAttack ? -0.65 : -0.32) + Math.sin(tSec * 12) * 0.14);
      const bGrad = c.createLinearGradient(0, -6, 0, 6);
      bGrad.addColorStop(0, "#ffffff"); bGrad.addColorStop(0.5, "#cbd5e1"); bGrad.addColorStop(1, "#475569");
      c.fillStyle = bGrad; c.beginPath(); c.moveTo(0, -5); c.lineTo(118, -3); c.lineTo(132, 0); c.lineTo(118, 5); c.lineTo(0, 5); c.closePath(); c.fill(); c.stroke();
      c.fillStyle = prof.trim; c.fillRect(-5, -14, 9, 28); c.strokeRect(-5, -14, 9, 28);
      c.restore();
    } else if (cfg.pose === "hand_seal_struggle") {
      c.fillStyle = prof.armor;
      c.beginPath(); c.moveTo(-36, -42); c.lineTo(-9, -8); c.lineTo(-9, 10); c.lineTo(-42, -16); c.closePath(); c.fill(); c.stroke();
      c.beginPath(); c.moveTo(36, -42); c.lineTo(9, -8); c.lineTo(9, 10); c.lineTo(42, -16); c.closePath(); c.fill(); c.stroke();
      c.fillStyle = baseSkin; c.beginPath(); c.arc(0, -6 + Math.sin(tSec * 20) * 2, 11, 0, Math.PI * 2); c.fill(); c.stroke();
    } else {
      const wave = isWalking ? Math.sin(tSec * 12) * 14 : (cfg.talking ? Math.sin(tSec * 6 * (talkSpeed || 1)) * 10 : Math.sin(tSec * 2.5) * 3);
      c.fillStyle = prof.armor;
      c.fillRect(-46, -44 - wave * 0.3, 15, 46); c.strokeRect(-46, -44 - wave * 0.3, 15, 46);
      c.fillRect(31, -44 + wave * 0.4, 15, 46); c.strokeRect(31, -44 + wave * 0.4, 15, 46);
      c.fillStyle = baseSkin;
      c.beginPath(); c.arc(-38, 6 - wave * 0.3, 8, 0, Math.PI * 2); c.fill(); c.stroke();
      c.beginPath(); c.arc(38, 6 + wave * 0.4, 8, 0, Math.PI * 2); c.fill(); c.stroke();
    }

    c.fillStyle = shadeSkin; c.fillRect(-9, -68, 18, 20); c.strokeRect(-9, -68, 18, 20);
    c.beginPath(); c.ellipse(-39, -104, 5.5, 10, -0.15, 0, Math.PI * 2); c.fill(); c.stroke();
    c.beginPath(); c.ellipse(39, -104, 5.5, 10, 0.15, 0, Math.PI * 2); c.fill(); c.stroke();

    const fGrad = c.createLinearGradient(-38, -148, 38, -60);
    fGrad.addColorStop(0, lightenHex(baseSkin, 1.04)); fGrad.addColorStop(0.62, baseSkin); fGrad.addColorStop(1, shadeSkin);
    c.fillStyle = fGrad; c.beginPath();
    const fShape = prof.faceShape || "sharp_hero";
    if (fShape === "soft_noble") {
      c.moveTo(-36, -120); c.quadraticCurveTo(-36, -150, 0, -150); c.quadraticCurveTo(36, -150, 36, -120);
      c.quadraticCurveTo(34, -84, 0, -64); c.quadraticCurveTo(-34, -84, -36, -120);
    } else if (fShape === "stoic_jaw" || fShape === "mature_noble") {
      c.moveTo(-40, -120); c.quadraticCurveTo(-40, -152, 0, -152); c.quadraticCurveTo(40, -152, 40, -120);
      c.lineTo(37, -86); c.lineTo(22, -68); c.lineTo(0, -60); c.lineTo(-22, -68); c.lineTo(-37, -86);
    } else if (fShape === "bulky_thug") {
      c.moveTo(-43, -118); c.quadraticCurveTo(-42, -150, 0, -150); c.quadraticCurveTo(42, -150, 43, -118);
      c.lineTo(41, -78); c.lineTo(24, -64); c.lineTo(-24, -64); c.lineTo(-41, -78);
    } else {
      c.moveTo(-38, -120); c.quadraticCurveTo(-38, -152, 0, -152); c.quadraticCurveTo(38, -152, 38, -120);
      c.lineTo(35, -92); c.lineTo(18, -72); c.lineTo(0, -61); c.lineTo(-18, -72); c.lineTo(-35, -92);
    }
    c.closePath(); c.fill(); c.stroke();

    const blinkCycle = (tSec + (cfg.seed || 0) * 1.37) % 3.2;
    const isBlinking = (blinkCycle > 3.04);
    const drawSharpEye = (ex, flipSign) => {
      c.save(); c.translate(ex, -103);
      if (isBlinking) {
        c.strokeStyle = "#09090b"; c.lineWidth = 3.2;
        c.beginPath(); c.moveTo(-11 * flipSign, 0); c.quadraticCurveTo(0, 4, 10 * flipSign, 1); c.stroke();
        c.restore(); return;
      }
      const eyeH = (cfg.expression === "shock_open") ? 10 : (fShape === "soft_noble" ? 8.8 : 7.5);
      c.fillStyle = "#ffffff";
      c.beginPath(); c.moveTo(-11 * flipSign, -2); c.quadraticCurveTo(0, -eyeH - 2, 10 * flipSign, 0); c.quadraticCurveTo(0, eyeH, -11 * flipSign, 2); c.closePath(); c.fill();
      const eyeCol = (cfg.expression === "red_sharingan") ? "#dc2626" : prof.eye;
      const irisGrad = c.createLinearGradient(0, -6, 0, 6);
      irisGrad.addColorStop(0, darkenHex(eyeCol, 0.45)); irisGrad.addColorStop(0.55, eyeCol); irisGrad.addColorStop(1, "#ffffff");
      c.fillStyle = irisGrad; c.beginPath(); c.ellipse(0, 0, cfg.expression === "shock_open" ? 4.4 : 5.8, cfg.expression === "shock_open" ? 5.0 : 6.5, 0, 0, Math.PI * 2); c.fill();
      c.fillStyle = "#09090b"; c.beginPath(); c.arc(0, 0, 2.6, 0, Math.PI * 2); c.fill();
      c.fillStyle = "#ffffff"; c.beginPath(); c.arc(-2.4, -2.6, 2.1, 0, Math.PI * 2); c.fill();
      c.strokeStyle = "#09090b"; c.lineWidth = 3.5;
      c.beginPath(); c.moveTo(-12 * flipSign, -3); c.quadraticCurveTo(0, -eyeH - 3, 11 * flipSign, 0); c.stroke();
      c.restore();
    };
    drawSharpEye(-16, 1); drawSharpEye(16, -1);

    c.strokeStyle = "#09090b"; c.lineWidth = 2.6; c.beginPath();
    if (cfg.expression === "angry_shout" || cfg.expression === "red_sharingan") {
      c.moveTo(-28, -118); c.lineTo(-7, -111); c.moveTo(28, -118); c.lineTo(7, -111);
    } else if (cfg.expression === "sweat_pale" || cfg.expression === "shock_open") {
      c.moveTo(-27, -113); c.lineTo(-7, -119); c.moveTo(27, -113); c.lineTo(7, -119);
    } else {
      c.moveTo(-27, -116); c.lineTo(-7, -114); c.moveTo(27, -116); c.lineTo(7, -114);
    }
    c.stroke();

    const mouthOpen = (cfg.expression === "shock_open") ? 9.5 : (cfg.talking ? (2.2 + Math.abs(Math.sin(tSec * 16)) * 8.0) : 1.5);
    c.fillStyle = "#9f1239"; c.beginPath(); c.ellipse(0, -78, 8.5, mouthOpen, 0, 0, Math.PI * 2); c.fill(); c.stroke();

    const hGrad = c.createLinearGradient(-48, -162, 46, -90);
    hGrad.addColorStop(0, lightenHex(prof.hairHi, 1.2)); hGrad.addColorStop(0.28, prof.hair); hGrad.addColorStop(0.75, prof.hair); hGrad.addColorStop(1, darkenHex(prof.hair, 0.42));
    c.fillStyle = hGrad; c.beginPath();
    if (prof.hairStyle === "slicked_back") {
      c.moveTo(-42, -96); c.quadraticCurveTo(-48, -152, 0, -162); c.quadraticCurveTo(48, -152, 42, -96);
      c.lineTo(35, -128); c.lineTo(12, -134); c.lineTo(0, -124); c.lineTo(-14, -134); c.lineTo(-35, -128);
    } else if (prof.hairStyle === "swept_short" || prof.hairStyle === "ponytail_warrior") {
      c.moveTo(-44, -92); c.quadraticCurveTo(-50, -150, 0, -162); c.quadraticCurveTo(50, -150, 44, -92);
      c.lineTo(28, -118); c.lineTo(8, -104); c.lineTo(-12, -120); c.lineTo(-30, -102);
    } else {
      c.moveTo(-44, -90); c.quadraticCurveTo(-50, -148, 0, -162); c.quadraticCurveTo(50, -148, 44, -90);
      c.lineTo(34, -120); c.lineTo(20, -96); c.lineTo(8, -122); c.lineTo(-2, -94); c.lineTo(-14, -122); c.lineTo(-26, -98); c.lineTo(-34, -118);
    }
    c.closePath(); c.fill(); c.stroke();

    const hat = prof.hatStyle || prof.accessory || "none";
    if (hat === "tiara_ruby") {
      c.fillStyle = "#facc15"; c.beginPath(); c.moveTo(-24, -134); c.lineTo(-12, -144); c.lineTo(0, -150); c.lineTo(12, -144); c.lineTo(24, -134); c.lineTo(0, -138); c.closePath(); c.fill(); c.stroke();
      c.fillStyle = gemCol; c.beginPath(); c.arc(0, -143, 3.8, 0, Math.PI * 2); c.fill();
    } else if (hat === "royal_crown") {
      c.fillStyle = "#facc15"; c.beginPath(); c.moveTo(-26, -145); c.lineTo(-28, -168); c.lineTo(-14, -156); c.lineTo(0, -174); c.lineTo(14, -156); c.lineTo(28, -168); c.lineTo(26, -145); c.closePath(); c.fill(); c.stroke();
    } else if (hat === "visor_circlet") {
      c.fillStyle = "#cbd5e1"; c.beginPath(); c.moveTo(-38, -124); c.lineTo(0, -130); c.lineTo(38, -124); c.lineTo(36, -116); c.lineTo(0, -120); c.lineTo(-36, -116); c.closePath(); c.fill(); c.stroke();
      c.fillStyle = gemCol; c.beginPath(); c.arc(0, -123, 4.5, 0, Math.PI * 2); c.fill();
    }

    c.strokeStyle = "rgba(255, 255, 255, 0.62)"; c.lineWidth = 3.0;
    c.beginPath(); c.arc(0, -138, 30, Math.PI * 1.25, Math.PI * 1.75); c.stroke();

    executeCharacterCustomCanvasCode(c, prof, tSec);
    c.filter = "none";
    c.restore();
  }

  function drawMagicProjectilesOverlay(c, W, H, sc, lay, spkSide, sceneProg, tSec, isPixelMode) {
    if (!hasMagicProjectileInScene(sc)) return;
    const isFromRight = (spkSide === "right");
    const startX = isFromRight ? (W * (lay.charRight ? lay.charRight.x : 0.68) - 45) : (W * (lay.charLeft ? lay.charLeft.x : 0.30) + 45);
    const startY = H * (lay.charLeft ? lay.charLeft.y : 0.67) - 38;
    const endX = isFromRight ? (W * 0.12) : (W * 0.90);
    const dir = isFromRight ? -1 : 1;
    const isCrimson = /แดง|เพลิง|ไฟ|สีชาด/.test(String(sc.dialogue || sc.narration || ""));
    const coreCol = isCrimson ? "#ef4444" : "#38bdf8";
    const glowCol = isCrimson ? "#f97316" : "#60a5fa";

    c.save();
    if (!isPixelMode) {
      c.save(); c.translate(startX, startY); c.scale(0.45, 1.0); c.rotate(tSec * 6);
      c.strokeStyle = coreCol; c.shadowColor = glowCol; c.shadowBlur = 18; c.lineWidth = 3.5;
      c.beginPath(); c.arc(0, 0, 42, 0, Math.PI * 2); c.stroke();
      c.beginPath(); c.arc(0, 0, 26, 0, Math.PI * 2); c.stroke();
      c.restore();
    }
    [0, 0.14, 0.28].forEach((delay, bIdx) => {
      const localT = (sceneProg * 1.45) - delay;
      if (localT < 0) return;
      const p = localT % 1.0;
      const bx = startX + (endX - startX) * p;
      const by = startY + ([-14, 4, 20][bIdx]) + Math.sin(p * Math.PI * 3 + bIdx) * 6;
      if (isPixelMode) {
        c.fillStyle = glowCol; c.fillRect(Math.round(bx - dir * 12), Math.round(by - 2), 12, 4);
        c.fillStyle = coreCol; c.fillRect(Math.round(bx - 4), Math.round(by - 4), 8, 8);
      } else {
        const tailLen = 85;
        const trailGrad = c.createLinearGradient(bx, by, bx - dir * tailLen, by);
        trailGrad.addColorStop(0, coreCol); trailGrad.addColorStop(0.5, glowCol); trailGrad.addColorStop(1, "rgba(0,0,0,0)");
        c.fillStyle = trailGrad;
        c.beginPath(); c.moveTo(bx, by - 11); c.lineTo(bx - dir * tailLen, by); c.lineTo(bx, by + 11); c.closePath(); c.fill();
        c.shadowColor = coreCol; c.shadowBlur = 22;
        c.fillStyle = coreCol; c.beginPath(); c.arc(bx, by, 13, 0, Math.PI * 2); c.fill();
        c.fillStyle = "#ffffff"; c.beginPath(); c.arc(bx + dir * 2, by, 6.5, 0, Math.PI * 2); c.fill();
        c.shadowBlur = 0;
        if (p > 0.85) {
          c.strokeStyle = "#fef08a"; c.lineWidth = 3;
          c.beginPath(); c.arc(bx, by, (p - 0.85) * 280, 0, Math.PI * 2); c.stroke();
        }
      }
    });
    c.restore();
  }

  function drawHeroPropCloseUp(c, W, H, sc, lay, sceneProg, tSec) {
    const propLabel = String(sc.focusProp || sc.dialogue || sc.narration || "วัตถุโบราณ").trim();
    const isEgg = /ไข่|ฟัก|เปลือก/.test(propLabel);
    const isBlade = /ดาบ|กระบี่|หอก|อาวุธ/.test(propLabel);
    const cx = W * 0.50, cy = H * 0.47;
    const zoomPush = 1.0 + sceneProg * 0.25;

    c.save();
    c.fillStyle = "rgba(5, 9, 20, 0.76)";
    c.fillRect(0, 0, W, H);
    const cone = c.createLinearGradient(cx, 0, cx, H);
    cone.addColorStop(0, "rgba(250, 204, 21, 0.34)"); cone.addColorStop(1, "rgba(56, 189, 248, 0.0)");
    c.fillStyle = cone;
    c.beginPath(); c.moveTo(cx - 80, 0); c.lineTo(cx + 80, 0); c.lineTo(cx + 300, H); c.lineTo(cx - 300, H); c.closePath(); c.fill();

    c.translate(cx, cy); c.scale(zoomPush, zoomPush);
    c.save(); c.rotate(tSec * 0.8);
    c.strokeStyle = "#38bdf8"; c.shadowColor = "#38bdf8"; c.shadowBlur = 26; c.lineWidth = 3.5;
    c.beginPath(); c.arc(0, 0, 165, 0, Math.PI * 2); c.stroke();
    c.setLineDash([14, 10]); c.beginPath(); c.arc(0, 0, 134, 0, Math.PI * 2); c.stroke();
    c.restore();

    if (isEgg) {
      const shake = Math.sin(tSec * 28) * (sceneProg > 0.35 ? 4 : 1);
      c.save(); c.translate(shake, 0);
      const eggGrad = c.createRadialGradient(-24, -30, 10, 0, 0, 115);
      eggGrad.addColorStop(0, "#fef08a"); eggGrad.addColorStop(0.45, "#d97706"); eggGrad.addColorStop(1, "#451a03");
      c.fillStyle = eggGrad; c.shadowColor = "#facc15"; c.shadowBlur = 32;
      c.beginPath(); c.ellipse(0, 0, 78, 104, 0, 0, Math.PI * 2); c.fill();
      c.strokeStyle = "#38bdf8"; c.shadowColor = "#ffffff"; c.shadowBlur = 18; c.lineWidth = 4.5;
      c.beginPath(); c.moveTo(-14, -58); c.lineTo(14, -22); c.lineTo(-18, 12); c.lineTo(22, 48); c.stroke();
      c.restore();
    } else if (isBlade) {
      c.save(); c.rotate(-0.6 + Math.sin(tSec * 2) * 0.08);
      const bGrad = c.createLinearGradient(-14, -140, 14, 140);
      bGrad.addColorStop(0, "#ffffff"); bGrad.addColorStop(0.5, "#38bdf8"); bGrad.addColorStop(1, "#1e3a8a");
      c.fillStyle = bGrad; c.shadowColor = "#38bdf8"; c.shadowBlur = 28;
      c.beginPath(); c.moveTo(0, -145); c.lineTo(18, -95); c.lineTo(12, 75); c.lineTo(-12, 75); c.lineTo(-18, -95); c.closePath(); c.fill();
      c.fillStyle = "#facc15"; c.fillRect(-44, 72, 88, 16); c.fillRect(-9, 88, 18, 52);
      c.restore();
    } else {
      c.save(); c.rotate(Math.sin(tSec * 1.5) * 0.25);
      const ringGrad = c.createLinearGradient(-95, -95, 95, 95);
      ringGrad.addColorStop(0, "#fef08a"); ringGrad.addColorStop(0.5, "#f59e0b"); ringGrad.addColorStop(1, "#78350f");
      c.strokeStyle = ringGrad; c.shadowColor = "#facc15"; c.shadowBlur = 28; c.lineWidth = 22;
      c.beginPath(); c.arc(0, 0, 88, 0, Math.PI * 2); c.stroke();
      c.fillStyle = "#38bdf8"; c.beginPath(); c.arc(0, -88, 18, 0, Math.PI * 2); c.fill();
      c.restore();
    }

    c.strokeStyle = "#facc15"; c.lineWidth = 3;
    c.beginPath(); c.moveTo(65, -35); c.lineTo(120, -100); c.lineTo(245, -100); c.stroke();
    c.fillStyle = "rgba(15, 23, 42, 0.92)"; c.fillRect(120, -132, 165, 28);
    c.fillStyle = "#facc15"; c.font = "800 14px Kanit, sans-serif"; c.textAlign = "left";
    c.fillText(propLabel.slice(0, 20), 128, -112);
    c.restore();
  }

  function drawHologramSystemWindow(c, W, H, sysText, layWin, sceneProg, tSec) {
    if (!sysText || !String(sysText).trim()) return;
    const curFrame = Math.floor(sceneProg * 90);
    const springScale = RemotionMotion.spring({ frame: curFrame, fps: 30, damping: 11, stiffness: 165 });
    const scalePop = Math.max(0.05, springScale) * ((layWin && layWin.scale) || 1.0);
    const cx = W * ((layWin && layWin.x) || 0.50);
    const cy = H * ((layWin && layWin.y) || 0.23);

    c.save(); c.translate(cx, cy); c.scale(scalePop, scalePop);
    const boxW = Math.min(W * 0.86, 610), boxH = 108;
    const bgGrad = c.createLinearGradient(0, -boxH / 2, 0, boxH / 2);
    bgGrad.addColorStop(0, "rgba(12, 74, 110, 0.92)"); bgGrad.addColorStop(1, "rgba(15, 23, 42, 0.96)");
    c.fillStyle = bgGrad; c.shadowColor = "#38bdf8"; c.shadowBlur = 18 + Math.sin(tSec * 8) * 4;
    c.strokeStyle = "#38bdf8"; c.lineWidth = 3;
    c.beginPath();
    if (c.roundRect) c.roundRect(-boxW / 2, -boxH / 2, boxW, boxH, 14); else c.rect(-boxW / 2, -boxH / 2, boxW, boxH);
    c.fill(); c.stroke(); c.shadowBlur = 0;
    c.fillStyle = "rgba(56, 189, 248, 0.25)"; c.fillRect(-boxW / 2 + 4, -boxH / 2 + 4, boxW - 8, 28);
    c.font = "800 15px Kanit, sans-serif"; c.fillStyle = "#7dd3fc"; c.textAlign = "left";
    c.fillText("SYSTEM NOTIFICATION", -boxW / 2 + 16, -boxH / 2 + 23);
    c.font = "800 22px Kanit, sans-serif"; c.fillStyle = "#fef08a"; c.textAlign = "center";
    c.fillText(String(sysText).slice(0, 44), 0, 20);
    c.restore();
  }

  function draw8BitPixelSprite(pCtx, px, py, prof, cfg, tSec) {
    pCtx.save();
    const isWalking = (cfg.pose === "walk_forward" || cfg.pose === "dash_attack");
    const bob = Math.round(Math.abs(Math.sin(tSec * (isWalking ? 10 : 4))) * -2);
    pCtx.translate(Math.round(px), Math.round(py + bob));
    if (cfg.flipX) pCtx.scale(-1, 1);
    pCtx.fillStyle = "rgba(0,0,0,0.45)"; pCtx.fillRect(-8, 16, 16, 3);
    const capeWave = Math.round(Math.sin(tSec * 6) * 2);
    pCtx.fillStyle = prof.cape || "#0f172a"; pCtx.fillRect(-8 + capeWave, -8, 16, 20);
    const legStep = isWalking ? Math.round(Math.sin(tSec * 12) * 3) : 0;
    pCtx.fillStyle = "#1e293b"; pCtx.fillRect(-5, 6, 4, 10 + legStep); pCtx.fillRect(1, 6, 4, 10 - legStep);
    pCtx.fillStyle = prof.armor || "#991b1b"; pCtx.fillRect(-6, -8, 12, 14);
    pCtx.fillStyle = prof.trim || "#f59e0b"; pCtx.fillRect(-2, -7, 4, 12);
    pCtx.fillStyle = prof.skin || "#ffedd5"; pCtx.fillRect(-6, -20, 12, 12);
    pCtx.fillStyle = prof.hair || "#1e3a8a"; pCtx.fillRect(-7, -23, 14, 5); pCtx.fillRect(-7, -20, 2, 6); pCtx.fillRect(5, -20, 2, 6);
    pCtx.fillStyle = prof.eye || "#2563eb"; pCtx.fillRect(-4, -15, 2, 2); pCtx.fillRect(2, -15, 2, 2);
    pCtx.fillStyle = (cfg.talking && Math.sin(tSec * 16) > 0) ? "#9f1239" : "#78350f";
    pCtx.fillRect(-2, -11, 4, 2);
    pCtx.restore();
  }

  function renderRetro8Bit(c, W, H, sc, lay, charVault, spkSide, isSpeaking, sceneProg, tSec) {
    const pW = W < H ? 135 : 240, pH = W < H ? 240 : 135;
    if (!retroOffscreenCanvas) retroOffscreenCanvas = document.createElement("canvas");
    retroOffscreenCanvas.width = pW; retroOffscreenCanvas.height = pH;
    const pCtx = retroOffscreenCanvas.getContext("2d");
    pCtx.imageSmoothingEnabled = false;
    const skyBands = ["#0f172a", "#1e1b4b", "#312e81", "#3730a3"];
    const bandH = Math.ceil((pH * 0.72) / skyBands.length);
    skyBands.forEach((col, i) => { pCtx.fillStyle = col; pCtx.fillRect(0, i * bandH, pW, bandH); });
    pCtx.fillStyle = "#fef08a"; pCtx.fillRect(Math.round(pW * 0.78), Math.round(pH * 0.14), 14, 14);
    const gY = Math.round(pH * 0.72);
    pCtx.fillStyle = "#14532d"; pCtx.fillRect(0, gY, pW, pH - gY);
    const pL = resolveCharacterProfile(sc.leftChar, charVault);
    const pR = resolveCharacterProfile(sc.rightChar, charVault);
    if (lay.charLeft && lay.charLeft.visible) draw8BitPixelSprite(pCtx, pW * lay.charLeft.x, gY - 16, pL, { pose: sc.puppetPose, talking: isSpeaking && spkSide === "left", flipX: false }, tSec);
    if (lay.charRight && lay.charRight.visible) draw8BitPixelSprite(pCtx, pW * lay.charRight.x, gY - 16, pR, { pose: sc.puppetPose, talking: isSpeaking && spkSide === "right", flipX: true }, tSec);
    drawMagicProjectilesOverlay(pCtx, pW, pH, sc, lay, spkSide, sceneProg, tSec, true);
    c.save(); c.imageSmoothingEnabled = false; c.drawImage(retroOffscreenCanvas, 0, 0, W, H);
    c.fillStyle = "rgba(0,0,0,0.16)"; for (let sy = 0; sy < H; sy += 4) c.fillRect(0, sy, W, 2);
    c.restore();
  }

  function drawFlatVectorChar(c, x, y, scale, rawProfile, cfg, tSec) {
    c.save();
    const prof = normalizeCharProfile(rawProfile);
    const bob = Math.sin(tSec * 2.8 + (cfg.seed || 0)) * 4;
    c.translate(x, y + bob); c.scale(scale, scale);
    if (cfg.flipX) c.scale(-1, 1);
    c.fillStyle = "rgba(15,23,42,0.22)"; c.beginPath(); c.ellipse(0, 88, 28, 7, 0, 0, Math.PI * 2); c.fill();
    c.fillStyle = "#16181f"; c.fillRect(-17, 26, 13, 56); c.fillRect(4, 26, 13, 56);
    c.fillStyle = prof.armor || "#1b1d24"; c.fillRect(-21, -28, 42, 56);
    c.fillStyle = prof.skin || "#f5cbb0"; c.beginPath(); c.arc(0, -52, 22, 0, Math.PI * 2); c.fill();
    c.fillStyle = prof.hair || "#1e293b"; c.beginPath(); c.arc(0, -60, 24, Math.PI, Math.PI * 2); c.fill();
    c.fillStyle = "#141418"; c.fillRect(-23, -61, 46, 14);
    if (cfg.talking) {
      c.fillStyle = "#9f1239"; c.beginPath(); c.ellipse(0, -39, 5.5, 2 + Math.abs(Math.sin(tSec * 15)) * 5, 0, 0, Math.PI * 2); c.fill();
    }
    c.restore();
  }

  function renderFlatVector(c, W, H, sc, lay, charVault, spkSide, isSpeaking, sceneProg, tSec) {
    const skyGrad = c.createLinearGradient(0, 0, 0, H * 0.75);
    skyGrad.addColorStop(0, "#090d1a"); skyGrad.addColorStop(1, "#1a233a");
    c.fillStyle = skyGrad; c.fillRect(0, 0, W, H);
    c.fillStyle = "#e8ecf5"; c.shadowColor = "rgba(232,236,245,0.55)"; c.shadowBlur = 32;
    c.beginPath(); c.arc(W * 0.82, H * 0.14, Math.min(W, H) * 0.065, 0, Math.PI * 2); c.fill(); c.shadowBlur = 0;
    const gY = H * 0.71;
    [0.05, 0.25, 0.48, 0.72, 0.92].forEach(rx => {
      const tx = W * rx;
      c.fillStyle = "#141923"; c.beginPath(); c.moveTo(tx - W * 0.12, gY); c.lineTo(tx, gY - H * 0.36); c.lineTo(tx + W * 0.12, gY); c.closePath(); c.fill();
    });
    const snowGrad = c.createLinearGradient(0, gY, 0, H);
    snowGrad.addColorStop(0, "#dfe3eb"); snowGrad.addColorStop(1, "#c8cdd8");
    c.fillStyle = snowGrad; c.fillRect(0, gY, W, H - gY);
    const pL = resolveCharacterProfile(sc.leftChar, charVault);
    const pR = resolveCharacterProfile(sc.rightChar, charVault);
    if (lay.charLeft && lay.charLeft.visible) drawFlatVectorChar(c, W * lay.charLeft.x, gY - 56, 1.45 * (lay.charLeft.scale || 1), pL, { talking: isSpeaking && spkSide === "left", flipX: false, seed: 0.4 }, tSec);
    if (lay.charRight && lay.charRight.visible) drawFlatVectorChar(c, W * lay.charRight.x, gY - 56, 1.45 * (lay.charRight.scale || 1), pR, { talking: isSpeaking && spkSide === "right", flipX: true, seed: 1.9 }, tSec);
    drawMagicProjectilesOverlay(c, W, H, sc, lay, spkSide, sceneProg, tSec, false);
  }

  function renderAt(canvas, tSec, data) {
    if (!canvas || !data || !Array.isArray(data.scenes) || data.scenes.length === 0) return;
    const ctx = canvas.getContext("2d");
    const timings = data.timings || [];
    let curIdx = 0, sceneProg = 0, isSpeaking = false;

    for (let i = 0; i < timings.length; i++) {
      const tm = timings[i];
      if (tSec >= tm.start && tSec < tm.start + tm.duration) {
        curIdx = i;
        sceneProg = Math.min(1, Math.max(0, (tSec - tm.start) / (tm.duration || 1)));
        isSpeaking = tSec < (tm.start + (tm.audio_duration || tm.duration));
        break;
      }
      if (i === timings.length - 1 && tSec >= tm.start + tm.duration) {
        curIdx = i; sceneProg = 1; isSpeaking = false;
      }
    }

    const sc = data.scenes[curIdx] || data.scenes[0];
    const isPortrait = canvas.height > canvas.width;
    const virtW = isPortrait ? 720 : 1280;
    const virtH = isPortrait ? 1280 : 720;

    ctx.save();
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.scale(canvas.width / virtW, canvas.height / virtH);

    const customMod = global.__EPISODE_MODULES__[0];
    if (customMod && typeof customMod.renderFrame === "function") {
      customMod.renderFrame(ctx, virtW, virtH, curIdx, sceneProg, tSec, isSpeaking);
      ctx.restore();
      return;
    }

    const charVault = data._builtCharVault || (data._builtCharVault = buildCharVaultFromData(data));
    const locVault = Object.assign({}, BASE_LOCATION_VAULT, data.location_vault || {});
    const lay = sc.elemLayout || applyCameraCutPreset(sc);
    const spkSide = resolveSceneSpeakerSide(sc);
    const renderMode = (data.renderMode || "anime_25d_sharp").toLowerCase();

    if (renderMode === "retro_8bit") {
      renderRetro8Bit(ctx, virtW, virtH, sc, lay, charVault, spkSide, isSpeaking, sceneProg, tSec);
    } else if (renderMode === "flat_vector_story") {
      renderFlatVector(ctx, virtW, virtH, sc, lay, charVault, spkSide, isSpeaking, sceneProg, tSec);
    } else {
      const sceneFrame = Math.floor(sceneProg * 90);
      const eased = easeInOutCubic(sceneProg);
      const mot = sc.cameraMotion || "zoom_in";
      const isWalkCut = (sc.camCut === "walk_journey" || sc.puppetPose === "walk_forward");
      const isDutchCut = (sc.camCut === "dutch_angle_tension");
      let zoom = 1.0, panPx = 0, shkX = 0, shkY = 0, camRot = 0;

      if (isDutchCut) { camRot = -0.055 + Math.sin(tSec * 1.8) * 0.012; zoom = 1.09; }
      if (isWalkCut) { zoom = 1.05; panPx = -tSec * 95; }
      else if (mot === "zoom_in") { zoom = Math.max(zoom, RemotionMotion.interpolate(sceneFrame, [0, 90], [1.0, 1.12], { clamp: true, easing: "easeInOut" })); panPx = (eased - 0.5) * 34; }
      else if (mot === "zoom_out") { zoom = Math.max(zoom, RemotionMotion.interpolate(sceneFrame, [0, 90], [1.13, 1.01], { clamp: true, easing: "easeInOut" })); panPx = (0.5 - eased) * 36; }
      else if (mot === "pan_left") { zoom = Math.max(zoom, 1.06); panPx = RemotionMotion.interpolate(sceneFrame, [0, 90], [45, -45], { clamp: true, easing: "easeInOut" }); }
      else if (mot === "pan_right") { zoom = Math.max(zoom, 1.06); panPx = RemotionMotion.interpolate(sceneFrame, [0, 90], [-45, 45], { clamp: true, easing: "easeInOut" }); }
      else if (mot === "dramatic_push") { zoom = Math.max(zoom, 1.0 + Math.pow(eased, 2) * 0.16); }
      else if (mot === "impact_shake") { zoom = 1.08; const d = Math.max(0, 1 - sceneProg * 2.5); shkX = Math.sin(tSec * 58) * 12 * d; shkY = Math.cos(tSec * 52) * 8 * d; }

      const pL = resolveCharacterProfile(sc.leftChar || sc.actor_name, charVault);
      const pR = resolveCharacterProfile(sc.rightChar, charVault);
      const baseScale = isPortrait ? 1.32 : 1.22;

      ctx.save();
      ctx.translate(virtW * 0.5 + shkX, virtH * 0.5 + shkY);
      if (camRot !== 0) ctx.rotate(camRot);
      ctx.scale(zoom, zoom);
      ctx.translate(-virtW * 0.5, -virtH * 0.5);

      drawLayered25DScene(ctx, virtW, virtH, sc.theme || "courtyard_day_2d", locVault, tSec, panPx);

      const isPropCut = (sc.camCut === "ecu_hero_prop" || sc.camCut === "top_down_flatlay" || sc.camCut === "ECU_PROP" || sc.camCut === "TOP_DOWN_90");
      if (isPropCut) {
        drawHeroPropCloseUp(ctx, virtW, virtH, sc, lay, sceneProg, tSec);
      } else {
        if (sc.fxOverlay === "magic_aura_behind" || sc.fxOverlay === "mana_aura_burst" || renderMode === "cinematic_drama") {
          ctx.save(); ctx.translate(virtW * 0.50, virtH * 0.48); ctx.rotate(tSec * 0.7);
          ctx.strokeStyle = sc.fxOverlay === "mana_aura_burst" ? "#f59e0b" : "#38bdf8";
          ctx.shadowColor = ctx.strokeStyle; ctx.shadowBlur = 20; ctx.lineWidth = 3.5;
          ctx.beginPath(); ctx.arc(0, 0, 130, 0, Math.PI * 2); ctx.stroke();
          ctx.beginPath(); ctx.arc(0, 0, 96, 0, Math.PI * 2); ctx.stroke();
          ctx.restore();
        }

        const isOTS = (sc.camCut === "over_shoulder" || sc.camCut === "OTS_DIALOGUE");
        if (lay.charRight && lay.charRight.visible) {
          drawSharpAnimeCharacter(ctx, virtW * lay.charRight.x, virtH * lay.charRight.y, baseScale * (lay.charRight.scale || 1.06), pR, {
            flipX: true,
            pose: spkSide === "right" ? (hasMagicProjectileInScene(sc) ? "cast_shoot" : (sc.puppetPose || "point_talk")) : (sc.camCut === "action_clash" ? "dash_attack" : "crossed_arms"),
            expression: spkSide === "right" ? (sc.expression || "smirk_calm") : "smirk_calm",
            talking: isSpeaking && spkSide === "right", isPrimary: spkSide === "right", seed: 1.8
          }, tSec, sceneProg, 1.0);
        }
        if (lay.charLeft && lay.charLeft.visible) {
          drawSharpAnimeCharacter(ctx, virtW * lay.charLeft.x, virtH * lay.charLeft.y, baseScale * (lay.charLeft.scale || 1.1), pL, {
            pose: spkSide === "left" ? (hasMagicProjectileInScene(sc) ? "cast_shoot" : (sc.puppetPose || "point_talk")) : (sc.camCut === "action_clash" ? "dash_attack" : "crossed_arms"),
            expression: spkSide === "left" ? (sc.expression || "smirk_calm") : "smirk_calm",
            talking: isSpeaking && spkSide === "left", isPrimary: spkSide === "left", seed: 0.3,
            autoWalking: (renderMode === "cinematic_drama" || isWalkCut),
            blurPx: isOTS ? 3.5 : 0
          }, tSec, sceneProg, 1.0);
        }
      }

      drawMagicProjectilesOverlay(ctx, virtW, virtH, sc, lay, spkSide, sceneProg, tSec, false);

      if (sc.fxOverlay === "speed_lines" || sc.camCut === "action_clash" || hasMagicProjectileInScene(sc)) {
        ctx.save(); ctx.strokeStyle = "rgba(255,255,255,0.42)"; ctx.lineWidth = 3.5;
        for (let i = 0; i < 14; i++) {
          const y = ((i * 97 + tSec * 360) % virtH);
          const x0 = ((i * 213 + tSec * 1300) % (virtW + 250)) - 200;
          ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x0 + 210, y); ctx.stroke();
        }
        ctx.restore();
      }
      ctx.restore();

      const vig = ctx.createRadialGradient(virtW * 0.5, virtH * 0.5, virtW * 0.34, virtW * 0.5, virtH * 0.5, virtW * 0.72);
      vig.addColorStop(0, "rgba(0,0,0,0)"); vig.addColorStop(1, "rgba(0,0,0,0.36)");
      ctx.fillStyle = vig; ctx.fillRect(0, 0, virtW, virtH);
    }

    const sysText = sc.systemWindow || sc.rule_card_text || "";
    if (sysText && String(sysText).trim()) {
      drawHologramSystemWindow(ctx, virtW, virtH, sysText, lay.sysWin, sceneProg, tSec);
    }
    ctx.restore();
  }

  global.V23HyperEngine = { renderAt: renderAt };
})(window);
