// Entity: ซูมู่เฉิน | Type: HUMAN | Engine: SVG_CUTOUT_25D
// Summary: ตัวละครชายหนุ่มมาดคุณชายตระกูลซู สวมชุดคลุมเครื่องแบบนักเรียนอสูรโทนน้ำเงินเข้มขลิบทองและเทาเงิน ผมยาวปานกลางสีดำประกายน้ำเงิน ดวงตาเฉียบคมสีทองอำพัน มีริบบิ้นผูกผมและชายเสื้อสะบัดพริ้ว ขยับได้ทั้งการหายใจ กระพริบตา พูด ขยับแขนร่ายเวท และทรงผมสะบัดตามคลื่นลม
window.RIG_REGISTRY = window.RIG_REGISTRY || {};

window.RIG_REGISTRY = window.RIG_REGISTRY || {};
window.RIG_REGISTRY['ซูมู่เฉิน'] = function(container) {
  const NS = 'http://www.w3.org/2000/svg';
  
  let svgRoot = container.tagName && container.tagName.toLowerCase() === 'svg' ? container : null;
  if (!svgRoot) {
    svgRoot = document.createElementNS(NS, 'svg');
    svgRoot.setAttribute('viewBox', '0 0 800 1200');
    svgRoot.setAttribute('width', '100%');
    svgRoot.setAttribute('height', '100%');
    container.appendChild(svgRoot);
  }

  const defs = document.createElementNS(NS, 'defs');
  defs.innerHTML = `
    <linearGradient id="smc_robe_grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#1e293b"/>
      <stop offset="50%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#020617"/>
    </linearGradient>
    <linearGradient id="smc_gold_trim" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#f59e0b"/>
      <stop offset="50%" stop-color="#fbbf24"/>
      <stop offset="100%" stop-color="#d97706"/>
    </linearGradient>
    <linearGradient id="smc_hair_grad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#1e1b4b"/>
      <stop offset="100%" stop-color="#09090b"/>
    </linearGradient>
    <radialGradient id="smc_eye_iris" cx="50%" cy="45%" r="50%">
      <stop offset="0%" stop-color="#fde047"/>
      <stop offset="60%" stop-color="#d97706"/>
      <stop offset="100%" stop-color="#78350f"/>
    </radialGradient>
    <filter id="smc_shadow" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="0" dy="6" stdDeviation="6" flood-color="#000000" flood-opacity="0.45"/>
    </filter>
  `;
  svgRoot.appendChild(defs);

  const root = document.createElementNS(NS, 'g');
  root.setAttribute('id', 'rig_su_muchen');
  svgRoot.appendChild(root);

  // Hair Back / Ribbon
  const hairBack = document.createElementNS(NS, 'g');
  hairBack.setAttribute('transform-origin', '400 340');
  hairBack.innerHTML = `
    <path d="M350,330 C310,420 330,550 310,680 C340,640 370,520 380,420 Z" fill="url(#smc_hair_grad)"/>
    <path d="M450,330 C490,420 470,550 490,680 C460,640 430,520 420,420 Z" fill="url(#smc_hair_grad)"/>
    <path d="M395,350 C370,450 360,560 350,650 C380,590 410,480 405,350 Z" fill="#3b82f6" opacity="0.75"/>
  `;
  root.appendChild(hairBack);

  // Back Arm
  const armBack = document.createElementNS(NS, 'g');
  armBack.setAttribute('transform-origin', '470 420');
  armBack.innerHTML = `
    <g filter="url(#smc_shadow)">
      <path d="M470,420 Q530,520 540,620 L495,630 Q475,530 450,435 Z" fill="url(#smc_robe_grad)"/>
      <path d="M540,620 L555,670 Q535,685 520,670 L495,630 Z" fill="#fbcfe8" stroke="#f472b6" stroke-width="1.5"/>
      <path d="M495,615 L542,610 L545,625 L492,635 Z" fill="url(#smc_gold_trim)"/>
    </g>
  `;
  root.appendChild(armBack);

  // Torso / Coat
  const torso = document.createElementNS(NS, 'g');
  torso.setAttribute('transform-origin', '400 600');
  torso.innerHTML = `
    <g filter="url(#smc_shadow)">
      <!-- Outer Robe -->
      <path d="M330,420 Q400,395 470,420 L510,750 Q400,780 290,750 Z" fill="url(#smc_robe_grad)"/>
      <!-- Inner Vest -->
      <path d="M370,410 L400,520 L430,410 Q400,400 370,410 Z" fill="#e2e8f0"/>
      <path d="M360,430 L400,560 L440,430 L425,420 L400,525 L375,420 Z" fill="url(#smc_gold_trim)"/>
      <!-- Belt & Sash -->
      <rect x="350" y="570" width="100" height="36" rx="6" fill="#0284c7"/>
      <rect x="385" y="565" width="30" height="46" rx="4" fill="url(#smc_gold_trim)"/>
      <path d="M390,610 Q370,700 365,780 Q400,740 410,610 Z" fill="#0369a1" opacity="0.9"/>
      <!-- Collar -->
      <path d="M350,410 Q400,435 450,410 L455,385 Q400,410 345,385 Z" fill="url(#smc_gold_trim)"/>
    </g>
  `;
  root.appendChild(torso);

  // Head
  const head = document.createElementNS(NS, 'g');
  head.setAttribute('transform-origin', '400 360');

  // Face base
  const faceBase = document.createElementNS(NS, 'g');
  faceBase.innerHTML = `
    <polygon points="350,280 450,280 440,365 400,405 360,365" fill="#fed7aa" stroke="#fbd38d" stroke-width="1.5" filter="url(#smc_shadow)"/>
    <!-- Neck Shadow -->
    <path d="M380,385 L400,405 L420,385 L425,410 L375,410 Z" fill="#fdba74"/>
  `;
  head.appendChild(faceBase);

  // Eyes
  const eyes = document.createElementNS(NS, 'g');
  eyes.setAttribute('id', 'eyes');
  eyes.innerHTML = `
    <!-- Left Eye -->
    <g id="eye_left">
      <path d="M360,325 Q378,318 392,328" fill="none" stroke="#1e1b4b" stroke-width="4.5" stroke-linecap="round"/>
      <ellipse id="iris_l" cx="378" cy="332" rx="7" ry="9" fill="url(#smc_eye_iris)"/>
      <circle cx="375" cy="329" r="2.5" fill="#ffffff"/>
      <circle cx="381" cy="335" r="1.2" fill="#ffffff" opacity="0.8"/>
      <line id="lid_l" x1="360" y1="332" x2="394" y2="332" stroke="#fed7aa" stroke-width="0"/>
    </g>
    <!-- Right Eye -->
    <g id="eye_right">
      <path d="M408,328 Q422,318 440,325" fill="none" stroke="#1e1b4b" stroke-width="4.5" stroke-linecap="round"/>
      <ellipse id="iris_r" cx="422" cy="332" rx="7" ry="9" fill="url(#smc_eye_iris)"/>
      <circle cx="419" cy="329" r="2.5" fill="#ffffff"/>
      <circle cx="425" cy="335" r="1.2" fill="#ffffff" opacity="0.8"/>
      <line id="lid_r" x1="406" y1="332" x2="440" y2="332" stroke="#fed7aa" stroke-width="0"/>
    </g>
    <!-- Eyebrows (Smart/Stern) -->
    <path d="M356,314 Q376,306 394,316" fill="none" stroke="#0f172a" stroke-width="3.5" stroke-linecap="round"/>
    <path d="M406,316 Q424,306 444,314" fill="none" stroke="#0f172a" stroke-width="3.5" stroke-linecap="round"/>
    <!-- Nose bridge -->
    <path d="M400,328 L397,352 L402,354" fill="none" stroke="#f97316" stroke-width="2" stroke-linecap="round" opacity="0.6"/>
  `;
  head.appendChild(eyes);

  // Mouth
  const mouth = document.createElementNS(NS, 'g');
  mouth.setAttribute('id', 'mouth');
  mouth.innerHTML = `
    <path id="mouth_path" d="M390,372 Q400,375 410,372" fill="none" stroke="#b91c1c" stroke-width="3" stroke-linecap="round"/>
  `;
  head.appendChild(mouth);

  // Front Hair / Bangs
  const hairFront = document.createElementNS(NS, 'g');
  hairFront.innerHTML = `
    <path d="M345,285 Q400,240 455,285 Q470,350 455,380 L445,330 Q400,285 355,330 L345,285 Z" fill="url(#smc_hair_grad)"/>
    <path d="M370,270 Q395,315 390,345 Q405,310 420,290 Q435,325 430,345 Q445,305 440,270 Z" fill="#1e1b4b"/>
    <!-- Highlight streak -->
    <path d="M365,275 Q390,310 382,335" fill="none" stroke="#60a5fa" stroke-width="2" opacity="0.55" stroke-linecap="round"/>
  `;
  head.appendChild(hairFront);
  root.appendChild(head);

  // Front Arm (Gesture arm)
  const armFront = document.createElementNS(NS, 'g');
  armFront.setAttribute('transform-origin', '330 420');
  armFront.innerHTML = `
    <g filter="url(#smc_shadow)">
      <path d="M330,420 Q280,510 270,610 L315,620 Q335,520 355,430 Z" fill="url(#smc_robe_grad)"/>
      <path d="M270,610 L255,660 Q275,675 290,660 L315,620 Z" fill="#fed7aa" stroke="#fbd38d" stroke-width="1.5"/>
      <path d="M265,605 L315,615 L312,628 L262,620 Z" fill="url(#smc_gold_trim)"/>
    </g>
  `;
  root.appendChild(armFront);

  let currentState = 'IDLE';

  function setState(stateName) {
    currentState = stateName;
  }

  function update(timeSec, isSpeaking) {
    // Deterministic Breathing
    const breath = Math.sin(timeSec * 2.2);
    const scaleY = 1.0 + breath * 0.015;
    const rootY = breath * 2.5;
    root.setAttribute('transform', `translate(0, ${rootY}) scale(1.0, ${scaleY})`);

    // Secondary motion: Cloak / Hair Back sway
    const hairSway = Math.sin(timeSec * 3.2) * 4.0;
    hairBack.setAttribute('transform', `rotate(${hairSway})`);

    // Head slight nod and speaking sway
    const headTilt = Math.sin(timeSec * 1.8) * 1.5 + (isSpeaking ? Math.sin(timeSec * 8.0) * 1.8 : 0);
    head.setAttribute('transform', `rotate(${headTilt})`);

    // Eyes Deterministic Blink every 3.4 seconds
    const blinkTimer = timeSec % 3.4;
    const isBlinking = blinkTimer > 3.25 || currentState === 'SHOCKED' && (timeSec % 0.4 > 0.35);
    const irisL = eyes.querySelector('#iris_l');
    const irisR = eyes.querySelector('#iris_r');
    if (isBlinking) {
      irisL.setAttribute('ry', '1.2');
      irisR.setAttribute('ry', '1.2');
    } else {
      const shockedScale = currentState === 'SHOCKED' ? 6.0 : 9.0;
      irisL.setAttribute('ry', shockedScale.toString());
      irisR.setAttribute('ry', shockedScale.toString());
    }

    // Lip-sync / Mouth deformation
    const mouthPath = mouth.querySelector('#mouth_path');
    if (isSpeaking) {
      const talkAmp = Math.abs(Math.sin(timeSec * 14.0)) * 9.0;
      mouthPath.setAttribute('d', `M390,372 Q400,${372 + talkAmp} 410,372`);
    } else {
      if (currentState === 'SHOCKED') {
        mouthPath.setAttribute('d', 'M394,370 Q400,382 406,370');
      } else {
        // Calm, confident smirk
        mouthPath.setAttribute('d', 'M390,372 Q400,374 411,371');
      }
    }

    // Gestures per State
    if (currentState === 'CASTING') {
      const castArmAngle = -45 + Math.sin(timeSec * 4.0) * 6;
      armFront.setAttribute('transform', `rotate(${castArmAngle})`);
      armBack.setAttribute('transform', `rotate(${25 + Math.cos(timeSec * 4.0) * 4})`);
    } else if (currentState === 'SHOCKED') {
      armFront.setAttribute('transform', `rotate(-18) translate(-5, -6)`);
      armBack.setAttribute('transform', `rotate(12) translate(5, -6)`);
    } else {
      // IDLE / TALKING subtle sway
      const armFSway = Math.sin(timeSec * 2.0) * 2.5;
      const armBSway = -Math.sin(timeSec * 2.0) * 2.0;
      armFront.setAttribute('transform', `rotate(${armFSway})`);
      armBack.setAttribute('transform', `rotate(${armBSway})`);
    }
  }

  return {
    root,
    setState,
    update
  };
};
