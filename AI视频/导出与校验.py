#!/usr/bin/env python3
"""把 Markdown 提示词导出为 prompts.jsonl / 镜头表.csv，并做结构校验。"""
import csv
import io
import json
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
PROMPT_DIR = BASE / "提示词"
MANIFEST = BASE / "首帧" / "manifest.json"
ALIGN = "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."

HEAD = re.compile(
    r"^#{2,3} ([0-9]{2}-[0-9]{2}|T[0-9]{2}) · .*?分镜 (\d+) 秒 / 生成 (\d+) 秒", re.M
)
FRAME = re.compile(r"首帧：`([^`]+)`")


def parse_md(path: Path):
    text = path.read_text(encoding="utf-8")
    heads = list(HEAD.finditer(text))
    out = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        block = text[h.start():end]
        m = re.search(r"```text\n(.*?)\n```", block, re.S)
        if not m:
            continue
        frame = FRAME.search(block)
        out.append(
            {
                "episode": path.stem.replace("_H3提示词", ""),
                "shot": h.group(1),
                "storyboard_duration": int(h.group(2)),
                "generate_duration": int(h.group(3)),
                "first_frame": frame.group(1) if frame else "",
                "mode": "I2VA",
                "aspect": "9:16",
                "prompt_file": f"提示词/{path.name}",
                "prompt": m.group(1).strip(),
            }
        )
    return out


def validate(item):
    p = item["prompt"]
    errs = []
    lines = p.splitlines()
    if not lines or lines[0].strip() != ALIGN:
        errs.append("首行对齐指令不匹配")
    for field in ("integrated_multimodal_description:", "overall_soundscape:", "non_diegetic_music:"):
        n = p.count(field)
        if n != 1:
            errs.append(f"{field} 出现 {n} 次")
    order = [p.find(f) for f in ("integrated_multimodal_description:", "overall_soundscape:", "non_diegetic_music:")]
    if order != sorted(order) or -1 in order:
        errs.append("三字段顺序错误或缺失")
    if "[Shot 2]" in p:
        errs.append("出现 [Shot 2]，本套要求一镜一条")
    if p.count("<d>") != p.count("</d>"):
        errs.append("<d> 标签不配对")
    for d in re.findall(r"<d>(.*?)</d>", p, re.S):
        if "[Chinese]" not in d:
            errs.append("台词缺少 [Chinese] 标签")
        if not d.split("]", 1)[-1].strip():
            errs.append("台词为空")
    if re.search(r"<d>", p) and not re.search(r"\(S\d", p):
        errs.append("有台词但缺说话人 ID")
    if len(p) > 7000:
        errs.append(f"提示词过长 {len(p)}")
    if not 4 <= item["generate_duration"] <= 15:
        errs.append(f"生成时长 {item['generate_duration']} 超出 4–15 秒")
    if not (BASE / item["first_frame"]).exists():
        errs.append(f"首帧不存在 {item['first_frame']}")
    return errs


def main():
    items = []
    for md in sorted(PROMPT_DIR.glob("*_H3提示词.md")):
        items.extend(parse_md(md))

    seen = set()
    bad = 0
    for it in items:
        errs = validate(it)
        if it["shot"] in seen:
            errs.append("镜号重复")
        seen.add(it["shot"])
        it["errors"] = errs
        if errs:
            bad += 1
            print(f"[FAIL] {it['episode']} {it['shot']}: {'; '.join(errs)}")

    with io.open(BASE / "prompts.jsonl", "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")

    with io.open(BASE / "镜头表.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["集", "镜号", "分镜时长(秒)", "生成时长(秒)", "首帧", "模式", "状态", "备注"])
        for it in items:
            w.writerow(
                [
                    it["episode"],
                    it["shot"],
                    it["storyboard_duration"],
                    it["generate_duration"],
                    it["first_frame"],
                    it["mode"],
                    "待生成",
                    "；".join(it["errors"]),
                ]
            )

    print(f"\n{len(items)} 镜，{bad} 镜有结构问题；已写入 prompts.jsonl 与 镜头表.csv")


if __name__ == "__main__":
    main()
