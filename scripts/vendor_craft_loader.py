#!/usr/bin/env python3
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VENDOR_ROOT = REPO_ROOT / "vendor"


def extract_md_sections(rel_path: str, heading_prefixes: tuple[str, ...], max_per_sec: int = 900) -> str:
    fp = VENDOR_ROOT / rel_path
    if not fp.exists() or not fp.is_file():
        return ""
    md_text = fp.read_text(encoding="utf-8", errors="ignore")
    sections = []
    cur_head = None
    cur_buf = []

    def _flush():
        if cur_head and any(cur_head.startswith(p) for p in heading_prefixes):
            body = "\n".join(cur_buf).strip()
            if body:
                sections.append(f"{cur_head}\n{body[:max_per_sec]}")

    for ln in md_text.splitlines():
        if ln.startswith("# ") or ln.startswith("## "):
            _flush()
            cur_head = ln.strip()
            cur_buf = []
        else:
            cur_buf.append(ln)
    _flush()
    if not sections:
        return ""
    return f"=== [VERBATIM: vendor/{rel_path}] ===\n" + "\n\n".join(sections)


def read_txt_verbatim(rel_path: str, max_chars: int = 2000) -> str:
    fp = VENDOR_ROOT / rel_path
    if not fp.exists() or not fp.is_file():
        return ""
    txt = fp.read_text(encoding="utf-8", errors="ignore").strip()
    if not txt:
        return ""
    return f"=== [VERBATIM: vendor/{rel_path}] ===\n{txt[:max_chars]}"


def read_repo_agents_md(max_chars: int = 2400) -> str:
    fp = REPO_ROOT / "AGENTS.md"
    if not fp.exists() or not fp.is_file():
        return ""
    txt = fp.read_text(encoding="utf-8", errors="ignore").strip()
    return f"=== [CHANNEL RULES: AGENTS.md] ===\n{txt[:max_chars]}" if txt else ""


def read_humanizer_skill(max_chars: int = 2400) -> str:
    hdir = VENDOR_ROOT / "humanizer"
    if not hdir.exists():
        return ""
    for cand in (hdir / "SKILL.md", hdir / "skill.md", hdir / "README.md"):
        if cand.exists() and cand.stat().st_size > 200:
            txt = cand.read_text(encoding="utf-8", errors="ignore").strip()
            rel = str(cand.relative_to(VENDOR_ROOT))
            return f"=== [VERBATIM HUMANIZER: vendor/{rel}] ===\n{txt[:max_chars]}"
    mds = sorted([p for p in hdir.rglob("*.md") if p.is_file() and p.stat().st_size > 200])
    if mds:
        txt = mds[0].read_text(encoding="utf-8", errors="ignore").strip()
        rel = str(mds[0].relative_to(VENDOR_ROOT))
        return f"=== [VERBATIM HUMANIZER: vendor/{rel}] ===\n{txt[:max_chars]}"
    return ""


def load_3stage_vendor_packs(mode_key: str = "") -> tuple[str, str, str]:
    mode_u = str(mode_key or "").upper()
    is_walk = mode_u.startswith("WALK_")

    agents_txt = read_repo_agents_md(max_chars=2200)
    humanizer_txt = read_humanizer_skill(max_chars=2200)

    # STAGE 1: AGENTS.md + Dramaturgy + Retention + Storyboard Director + FilmAgent Screenwriter
    s1_blocks = [
        agents_txt,
        extract_md_sections(
            "visual-skills/video/references/dramaturgy.md",
            ("## 1.", "## 2.", "## 5.", "## 6.", "## 7."),
            max_per_sec=680,
        ),
        extract_md_sections(
            "visual-skills/video/references/retention.md",
            ("## 5.", "## 8.", "## 10."),
            max_per_sec=680,
        ),
        extract_md_sections(
            "ai-storyboard-director-v5.2/ai-storyboard-director5.2/ai-storyboard-director5.2-精编单文件.md",
            ("## 一、", "## 七、", "## 八、"),
            max_per_sec=850,
        ),
        read_txt_verbatim("FilmAgent/FilmAgent/Prompt/screenwriter_3.txt", max_chars=1050),
    ]
    stage1_pack = "\n\n".join(b for b in s1_blocks if b).strip()

    # STAGE 2: De-Slop + Prompt Framework + Camera/Light/Comp/Lens + Cheatsheet (จูนสำหรับ CF FLUX ฟรี 100%)
    s2_blocks = [
        extract_md_sections(
            "visual-skills/image/references/de-slop.md",
            ("## 3.", "## 4.", "## 5.", "## 7."),
            max_per_sec=650,
        ),
        extract_md_sections(
            "visual-skills/image/references/prompt-framework.md",
            ("## Universal Elements", "## Output Structure"),
            max_per_sec=600,
        ),
        extract_md_sections(
            "cinematic-video-prompt-skill/SKILL.md",
            ("## 2.", "## 5.", "## 8."),
            max_per_sec=700,
        ),
        extract_md_sections(
            "cinematic-video-prompt-skill/references/01-camera-angles-and-movement.md",
            ("## A.", "## C."),
            max_per_sec=850,
        ),
        extract_md_sections(
            "cinematic-video-prompt-skill/references/02-lighting.md",
            ("## Ánh sáng tự nhiên", "## Ánh sáng kịch tính"),
            max_per_sec=700,
        ),
        extract_md_sections(
            "cinematic-video-prompt-skill/references/03-composition.md",
            ("## Quy tắc nền tảng", "## Không gian & chiều sâu"),
            max_per_sec=700,
        ),
        extract_md_sections(
            "cinematic-video-prompt-skill/references/04-lens-technical-film.md",
            ("## A.", "## D."),
            max_per_sec=650,
        ),
        extract_md_sections(
            "ai-shortfilm-prompts/cheatsheet.md",
            ("## The 5-stage skeleton", "## 3 counter-intuitive rules", "## Camera + lens lookup", "## Pre-delivery checklist"),
            max_per_sec=650,
        ),
    ]
    if not is_walk:
        s2_blocks.insert(
            2,
            extract_md_sections(
                "visual-skills/image/references/storyboards.md",
                ("## Consistency Rules", "## Narrative Pacing"),
                max_per_sec=600,
            ),
        )
        s2_blocks.insert(
            3,
            extract_md_sections(
                "ai-storyboard-director-v5.2/ai-storyboard-director5.2/ai-storyboard-director5.2-精编单文件.md",
                ("## 人物档案锚", "## 场景档案锚"),
                max_per_sec=600,
            ),
        )
    stage2_pack = "\n\n".join(b for b in s2_blocks if b).strip()

    # STAGE 3: AGENTS.md + Humanizer (GitHub) + FilmAgent Debate-Judge + Visual-Skills Checks
    s3_blocks = [
        agents_txt,
        humanizer_txt,
        read_txt_verbatim("FilmAgent/FilmAgent/Prompt/shot_review.txt", max_chars=2200),
        read_txt_verbatim("FilmAgent/FilmAgent/Prompt/cinematographer.txt", max_chars=1300),
        extract_md_sections("visual-skills/video/references/dramaturgy.md", ("## 15.",), max_per_sec=950),
        extract_md_sections("visual-skills/video/references/retention.md", ("## 11.",), max_per_sec=950),
        extract_md_sections("visual-skills/image/references/de-slop.md", ("## 7.",), max_per_sec=800),
    ]
    stage3_pack = "\n\n".join(b for b in s3_blocks if b).strip()

    print(
        f"📚 [V8.6 Free-Only Upstream] Stage1={len(stage1_pack):,}c | Stage2(FLUX)={len(stage2_pack):,}c | Stage3(Humanizer+Judge)={len(stage3_pack):,}c",
        flush=True,
    )
    return stage1_pack, stage2_pack, stage3_pack


def _extract_python_prompt_strings(py_path: Path, max_chars: int = 1000) -> str:
    # แกะเฉพาะสตริง Prompt ตัวจริงออกจากไฟล์ .py ด้วย AST (ตัด import และโค้ดทิ้ง 100%)
    import ast as _ast
    try:
        raw = py_path.read_text(encoding="utf-8", errors="ignore")
        tree = _ast.parse(raw)
    except Exception:
        return ""
    found = []
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            if len(val) >= 120 and any(k in val.lower() for k in ("role", "task", "scene", "story", "script", "character", "shot", "novel", "continu", "prompt", "output", "you are", "narrative")):
                if val not in found:
                    found.append(val)
    found.sort(key=len, reverse=True)
    out = "\n\n".join(found[:2]).strip()
    return out[:max_chars]


def load_serial_continuity_vendor_pack(max_chars: int = 5200) -> str:
    # V8.9: ดึงกฎความต่อเนื่องตอนต่อตอนตัวจริง (Verbatim Prompt เท่านั้น ไม่ติด import/sci-fi)
    blocks = []

    # 1) หัวข้อ Continuity Interface ตัวจริงใน ai-storyboard-director-v5.2
    sb_cont = extract_md_sections(
        "ai-storyboard-director-v5.2/ai-storyboard-director5.2/ai-storyboard-director5.2-精编单文件.md",
        ("## 三、", "## 四、", "## 剧本切分总账", "## 人物档案锚"),
        max_per_sec=750,
    )
    if sb_cont:
        blocks.append(sb_cont)

    # 2) vendor/ViMax: ดึง camera-continuity/SKILL.md + แกะเฉพาะสตริง Prompt จริงใน agents/ และ agent_runtime/
    vmax_dir = VENDOR_ROOT / "ViMax"
    if vmax_dir.exists():
        cam_skill = vmax_dir / "agent_runtime/bundled_skills/camera-continuity/SKILL.md"
        if cam_skill.exists() and cam_skill.stat().st_size > 100:
            txt = cam_skill.read_text(encoding="utf-8", errors="ignore").strip()
            blocks.append(f"=== [VERBATIM VIMAX: vendor/ViMax/agent_runtime/bundled_skills/camera-continuity/SKILL.md] ===\n{txt[:900]}")

        py_targets = [
            vmax_dir / "agents/screenwriter.py",
            vmax_dir / "agents/novel_compressor.py",
            vmax_dir / "agents/storyboard_artist.py",
            vmax_dir / "agents/character_extractor.py",
            vmax_dir / "agent_runtime/prompts.py",
        ]
        agents_sub = vmax_dir / "agents"
        if agents_sub.exists():
            for p in sorted(agents_sub.glob("*.py")):
                if p not in py_targets:
                    py_targets.append(p)

        v_used = 0
        for fp in py_targets:
            if v_used >= 1650 or not fp.exists():
                continue
            prompt_only = _extract_python_prompt_strings(fp, max_chars=min(900, 1650 - v_used))
            if prompt_only:
                rel = str(fp.relative_to(VENDOR_ROOT))
                blocks.append(f"=== [VERBATIM VIMAX PROMPT: vendor/{rel}] ===\n{prompt_only}")
                v_used += len(prompt_only)

    # 3) vendor/ai-film-skills: หลีกเลี่ยง hard-sci-fi/maintenance/research เลือกสาย narrative/storyboard/character/continuity ตัวจริง
    afs_dir = VENDOR_ROOT / "ai-film-skills"
    if afs_dir.exists():
        all_mds = [
            p for p in afs_dir.rglob("*.md")
            if p.is_file()
            and p.stat().st_size > 300
            and p.name.lower() not in ("readme.md", "changelog.md")
            and "hard-sci-fi" not in str(p).lower()
            and "sci-fi" not in str(p).lower()
            and "maintenance" not in str(p).lower()
            and "frozen-packages" not in str(p).lower()
            and "research" not in str(p).lower()
        ]
        def _afs_rank(p: Path):
            rel_l = str(p.relative_to(afs_dir)).lower()
            is_exp = 1 if "experimental" in rel_l else 0
            kw_score = 0
            for kw in ("continu", "story", "script", "character", "series", "episode", "bible", "director", "storyboard"):
                if kw in rel_l:
                    kw_score -= 1
            is_skill = 0 if p.name.upper() == "SKILL.MD" else 1
            return (is_exp, kw_score, is_skill, len(rel_l))

        a_cands = sorted(all_mds, key=_afs_rank)
        a_used = 0
        for fp in a_cands:
            if a_used >= 1800:
                break
            raw = fp.read_text(encoding="utf-8", errors="ignore").strip()
            if not raw:
                continue
            rel = str(fp.relative_to(VENDOR_ROOT))
            take = min(950, 1800 - a_used)
            blocks.append(f"=== [VERBATIM AI-FILM-SKILLS: vendor/{rel}] ===\n{raw[:take]}")
            a_used += take

    out = "\n\n".join(b for b in blocks if b).strip()[:max_chars]
    if out:
        print(f"🔗 [V8.9 Continuity Vendor Pull] โหลด Prompt แท้ Verbatim {len(out):,} chars ({len(blocks)} blocks)", flush=True)
    return out
