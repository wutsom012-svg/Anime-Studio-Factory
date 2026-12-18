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
