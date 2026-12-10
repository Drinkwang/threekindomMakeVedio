#!/usr/bin/env python3
"""把 2x2 / 三连 / 单幅分镜页切成 H3 图生视频用的单镜首帧。

用法:
    python 裁切首帧.py                 # 处理全16集+30秒预告
    python 裁切首帧.py --only 第01集 30秒预告
输出:
    首帧/<集名>/<镜号>.jpg  1080x1920
    首帧/manifest.json
"""
import argparse
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
STORY_DIR = ROOT / "分镜"
OUT_ROOT = Path(__file__).resolve().parent / "首帧"
TARGET_W, TARGET_H = 1080, 1920

SHOT_RE = re.compile(
    r"\*\*(左上|右上|左下|右下|左|中|右|单帧)\s*·\s*([0-9A-Z]{2}-[0-9]{2}|T[0-9]{2})\s*·\s*"
    r"(\d{2}:\d{2})—(\d{2}:\d{2})（(\d+)秒）\*\*"
)
PAGE_RE = re.compile(r"^## 第0?([0-9]{1,2})页 · (.+?) · v([0-9]+)")


def read_shots(md: Path):
    pages, cur = [], None
    for line in md.read_text(encoding="utf-8").splitlines():
        m = PAGE_RE.match(line)
        if m:
            cur = {"page": int(m.group(1)), "shots": []}
            pages.append(cur)
            continue
        m = SHOT_RE.search(line)
        if m and cur is not None:
            pos, sid, start, end, dur = m.groups()
            cur["shots"].append(
                {"position": pos, "id": sid, "start": start, "end": end, "duration": int(dur)}
            )
    return pages


def read_trailer(md: Path):
    pages = [{"page": 1, "shots": []}, {"page": 2, "shots": []}, {"page": 3, "shots": []}]
    row = re.compile(r"^\|\s*(左上|右上|左下|右下|单帧)\s*\|\s*(T[0-9]{2})／(\d{2}:\d{2})—(\d{2}:\d{2})\s*\|")
    for line in md.read_text(encoding="utf-8").splitlines():
        m = row.match(line)
        if not m:
            continue
        pos, sid, start, end = m.groups()
        page = 1 if sid in ("T01", "T02", "T03", "T04") else 2 if sid in ("T05", "T06", "T07", "T08") else 3
        sec = int(end[:2]) * 60 + int(end[3:]) - (int(start[:2]) * 60 + int(start[3:]))
        pages[page - 1]["shots"].append(
            {"position": pos, "id": sid, "start": start, "end": end, "duration": sec}
        )
    return pages


def to_bands(idx, min_len=2):
    out = []
    for i in idx:
        if out and i == out[-1][1] + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [b for b in out if b[1] - b[0] + 1 >= min_len]


def find_image(folder: Path, page: int):
    cands = sorted(folder.glob(f"第{page:02d}页_*.jpg")) + sorted(folder.glob(f"第{page}页_*.jpg"))
    return cands[0] if cands else None


def split_axis(gray, axis, cells):
    """返回 cells 个 [start,end) 区间。优先用暗缝，失败则等分。"""
    dark = (gray < 12)
    cov = dark.mean(axis=1 if axis == "y" else 0)
    idx = np.where(cov > 0.95)[0].tolist()
    bands = to_bands(idx)
    span = gray.shape[0] if axis == "y" else gray.shape[1]
    lo = bands[0][1] + 1 if bands and bands[0][0] == 0 else 0
    hi = bands[-1][0] if bands and bands[-1][1] == span - 1 else span
    inner = [b for b in bands if b[0] > 0 and b[1] < span - 1]
    segs, prev = [], lo
    for b in inner:
        if b[0] - prev >= 8:
            segs.append((prev, b[0] - 1))
        prev = b[1] + 1
    if hi - prev >= 8:
        segs.append((prev, hi))
    if len(segs) == cells:
        return segs
    cuts = [round(lo + (hi - lo) * i / cells) for i in range(cells + 1)]
    return [(cuts[i], cuts[i + 1]) for i in range(cells)]


def cell_boxes(gray, n):
    if n == 1:
        return [(0, 0, gray.shape[1], gray.shape[0])]
    if n == 3:
        xs = split_axis(gray, "x", 3)
        (y0, y1) = split_axis(gray, "y", 1)[0]
        return [(x0, y0, x1, y1) for x0, x1 in xs]
    xs = split_axis(gray, "x", 2)
    ys = split_axis(gray, "y", 2)
    boxes = []
    for y0, y1 in ys:
        for x0, x1 in xs:
            boxes.append((x0, y0, x1, y1))
    return boxes  # TL, TR, BL, BR


def fit_916(img: Image.Image) -> Image.Image:
    """分镜格比 9:16 窄约 2%~3%，轻微横向拉伸比补黑边更不易穿帮。"""
    w, h = img.size
    target = 9 / 16
    if w / h < target:
        w = round(h * target)
    elif w / h > target:
        h = round(w / target)
    return img.resize((w, h), Image.LANCZOS).resize((TARGET_W, TARGET_H), Image.LANCZOS)


def process(name: str, md: Path, pages, manifest):
    folder = md.parent
    out_dir = OUT_ROOT / name
    out_dir.mkdir(parents=True, exist_ok=True)
    for page in pages:
        shots = page["shots"]
        if not shots:
            continue
        img_path = find_image(folder, page["page"])
        if not img_path:
            print(f"[skip] 缺图 {name} 第{page['page']}页")
            continue
        img = Image.open(img_path).convert("RGB")
        gray = np.array(img.convert("L"))
        boxes = cell_boxes(gray, len(shots))
        # 留 2px 内缩，避开黑缝
        for shot, (x0, y0, x1, y1) in zip(shots, boxes):
            panel = fit_916(img.crop((x0, y0, x1, y1)))
            dst = out_dir / f"{shot['id']}.jpg"
            panel.save(dst)
            manifest.append(
                {
                    "episode": name,
                    "page": page["page"],
                    "shot": shot["id"],
                    "start": shot["start"],
                    "end": shot["end"],
                    "duration": shot["duration"],
                    "source": img_path.name,
                    "crop": [x0, y0, x1, y1],
                    "first_frame": f"首帧/{name}/{shot['id']}.jpg",
                }
            )
        print(f"[ok] {name} 第{page['page']:02d}页 {len(shots)}镜 <- {img_path.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="只处理指定集名，如 第01集 30秒预告")
    args = ap.parse_args()

    targets = []
    for d in sorted(STORY_DIR.glob("第*集")):
        if d.is_dir() and (d / "分镜图总览.md").exists():
            targets.append((d.name, d / "分镜图总览.md", read_shots(d / "分镜图总览.md")))
    trailer_md = STORY_DIR / "30秒预告" / "分镜图总览.md"
    if trailer_md.exists():
        targets.append(("30秒预告", trailer_md, read_trailer(trailer_md)))

    manifest = []
    for name, md, pages in targets:
        if args.only and name not in args.only:
            continue
        process(name, md, pages, manifest)

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUT_ROOT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n共 {len(manifest)} 个首帧 -> {OUT_ROOT}")


if __name__ == "__main__":
    main()
