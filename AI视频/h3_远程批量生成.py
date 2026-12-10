#!/usr/bin/env python3
"""跨机/本机批量调用 Windows ComfyUI (MiniMax H3 I2VA) 生成分镜视频。

零第三方依赖（仅 Python 3 标准库），可直接放在 Mac 工程目录中远程调用 Win 端 8188 接口。

示例:
    # 1. 连通性与模板节点检查（不实际生成）
    python3 h3_远程批量生成.py --server http://192.168.1.96:8188 --check

    # 2. 试跑 30秒预告 第 T01 镜（一采 8G 安全分辨率 352x608）
    python3 h3_远程批量生成.py --server http://192.168.1.96:8188 --episode 30秒预告 --shots T01

    # 3. 跑一采+二采放大（352x608 -> 1.5x）
    python3 h3_远程批量生成.py --server http://192.168.1.96:8188 --mode 2pass --episode 30秒预告 --shots T01
"""
import argparse
import copy
import csv
import json
import mimetypes
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent
PROMPTS_FILE = BASE / "prompts.jsonl"
CSV_FILE = BASE / "镜头表.csv"
WORKFLOW_DIR = BASE / "workflows"
OUT_DIR = BASE / "成片"


def align_h3_frames(seconds: float, min_frames: int = 5, fps: int = 24) -> int:
    """按 ComfyUI nodes_minimax_h3.py 的 17k+5 规则向上吸附帧数。"""
    n = max(min_frames, round(seconds * fps))
    while n % 17 != 5:
        n += 1
    return n


def http_json(url: str, data: dict | None = None, timeout: int = 30) -> dict:
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_image(server: str, image_path: Path, subfolder: str = "h3_xuzhou", timeout: int = 60) -> str:
    boundary = f"----ComfyBoundary{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(image_path.name)[0] or "image/png"
    img_bytes = image_path.read_bytes()

    parts = []
    for name, val in [("overwrite", "true"), ("subfolder", subfolder), ("type", "input")]:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{image_path.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n".encode("utf-8")
        + img_bytes
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    payload = b"".join(parts)
    req = urllib.request.Request(
        f"{server}/upload/image",
        data=payload,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    sub = res.get("subfolder", "")
    name = res["name"]
    return f"{sub}/{name}" if sub else name


def download_file(server: str, info: dict, dest: Path, timeout: int = 120) -> None:
    params = urllib.parse.urlencode(
        {
            "filename": info["filename"],
            "subfolder": info.get("subfolder", ""),
            "type": info.get("type", "output"),
        }
    )
    url = f"{server}/view?{params}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        dest.write_bytes(resp.read())


def build_prompt_graph(
    template: dict,
    *,
    mode: str,
    uploaded_image: str,
    prompt_text: str,
    width: int,
    height: int,
    length: int,
    seed: int,
    unet_name: str,
    clip_name: str,
    steps: int,
    pass1_steps: int,
    scale: float,
    prefix: str,
) -> dict:
    wf = copy.deepcopy(template)
    wf["1"]["inputs"]["image"] = uploaded_image
    wf["2"]["inputs"]["clip_name"] = clip_name
    wf["5"]["inputs"]["prompt"] = prompt_text
    wf["5"]["inputs"]["width"] = width
    wf["5"]["inputs"]["height"] = height
    wf["5"]["inputs"]["length"] = length
    wf["7"]["inputs"]["unet_name"] = unet_name
    wf["14"]["inputs"]["noise_seed"] = seed

    if mode == "pass1":
        wf["16"]["inputs"]["steps"] = steps
        wf["20"]["inputs"]["filename_prefix"] = prefix
    else:
        wf["16"]["inputs"]["steps"] = steps
        wf["17"]["inputs"]["step"] = pass1_steps
        wf["21"]["inputs"]["mode.scale"] = scale
        wf["29"]["inputs"]["filename_prefix"] = prefix
    return wf


def check_server(server: str, template: dict) -> bool:
    stats = http_json(f"{server}/system_stats", timeout=10)
    sys_info = stats.get("system", {})
    devs = stats.get("devices", [])
    gpu = devs[0]["name"] if devs else "unknown"
    vram_gb = devs[0]["vram_total"] / (1024**3) if devs else 0
    ram_free_gb = sys_info.get("ram_free", 0) / (1024**3)
    print(f"[OK] ComfyUI {sys_info.get('comfyui_version')} | {gpu} ({vram_gb:.1f} GB VRAM) | 空闲内存 {ram_free_gb:.1f} GB")

    obj_info = http_json(f"{server}/object_info", timeout=20)
    missing = sorted({nd["class_type"] for nd in template.values() if nd["class_type"] not in obj_info})
    if missing:
        print(f"[FAIL] 模板中以下节点在服务端不存在: {missing}")
        return False
    print(f"[OK] 模板全部 {len(template)} 个节点校验通过")
    return True


def wait_for_result(server: str, prompt_id: str, poll_interval: float, timeout: int) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        hist = http_json(f"{server}/history/{prompt_id}", timeout=15)
        if prompt_id in hist:
            entry = hist[prompt_id]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                msgs = status.get("messages", [])
                raise RuntimeError(f"ComfyUI 执行失败: {msgs}")
            return entry
        time.sleep(poll_interval)
    raise TimeoutError(f"等待 {prompt_id} 超时（>{timeout}s）")


def pick_output_video(entry: dict, mode: str) -> dict:
    node_id = "20" if mode == "pass1" else "29"
    outputs = entry.get("outputs", {})
    node_out = outputs.get(node_id, {})
    files = node_out.get("gifs") or node_out.get("videos") or []
    if not files:
        for v in outputs.values():
            files = v.get("gifs") or v.get("videos") or []
            if files:
                break
    if not files:
        raise RuntimeError(f"未在输出中找到视频文件: {outputs}")
    # VHS_VideoCombine 开启音频时会同时输出 .mp4 和 -audio.mp4，优先选带音频的
    for f in files:
        if f.get("filename", "").endswith("-audio.mp4"):
            return f
    return files[-1]


def update_csv(updates: dict[tuple[str, str], tuple[str, str]]) -> None:
    if not CSV_FILE.exists() or not updates:
        return
    with CSV_FILE.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return
    header, body = rows[0], rows[1:]
    for r in body:
        key = (r[0], r[1])
        if key in updates:
            status, note = updates[key]
            r[6] = status
            r[7] = note
    with CSV_FILE.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(body)


def load_items(episodes: list[str] | None, shots: list[str] | None) -> list[dict]:
    items = []
    for line in PROMPTS_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        it = json.loads(line)
        if it.get("errors"):
            continue
        if episodes and it["episode"] not in episodes:
            continue
        if shots and it["shot"] not in shots:
            continue
        items.append(it)
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description="批量提交 MiniMax H3 I2VA 任务到局域网/本机 ComfyUI")
    ap.add_argument("--server", default="http://192.168.1.96:8188", help="ComfyUI 服务地址")
    ap.add_argument("--mode", choices=["pass1", "2pass"], default="pass1", help="pass1=一采直出，2pass=一采+二采放大")
    ap.add_argument("--episode", nargs="*", help="只跑指定集，如 30秒预告 第01集")
    ap.add_argument("--shots", nargs="*", help="只跑指定镜号，如 T01 01-01")
    ap.add_argument("--limit", type=int, default=0, help="最多处理几镜（0=不限）")
    ap.add_argument("--width", type=int, default=352, help="一采宽度（32的倍数，默认352）")
    ap.add_argument("--height", type=int, default=608, help="一采高度（32的倍数，默认608）")
    ap.add_argument("--steps", type=int, default=0, help="总步数（默认 pass1=4, 2pass=8）")
    ap.add_argument("--pass1-steps", type=int, default=6, help="2pass 模式下一采步数（默认6）")
    ap.add_argument("--scale", type=float, default=1.5, help="2pass 模式下潜空间放大倍率（默认1.5）")
    ap.add_argument("--unet", default="minimax_h3_fl2va_pruned_w4a8_mixed.safetensors", help="扩散模型文件名")
    ap.add_argument("--clip", default="qwen3vl_32b_minimax_h3_int8_convrot.safetensors", help="文本编码器文件名")
    ap.add_argument("--min-frames", type=int, default=107, help="最小帧数下限（默认107即4秒吸附帧，可改124）")
    ap.add_argument("--seed", type=int, default=-1, help="固定种子（-1 表示每镜随机）")
    ap.add_argument("--poll-interval", type=float, default=5.0, help="轮询间隔秒数")
    ap.add_argument("--timeout", type=int, default=1800, help="单镜最长等待秒数")
    ap.add_argument("--force", action="store_true", help="即使本地已有成片也重新生成")
    ap.add_argument("--check", action="store_true", help="仅检查服务端连通性、节点与待跑清单，不提交任务")
    args = ap.parse_args()

    server = args.server.rstrip("/")
    tpl_name = "h3_i2va_8g_pass1_api.json" if args.mode == "pass1" else "h3_i2va_8g_2pass_api.json"
    template = json.loads((WORKFLOW_DIR / tpl_name).read_text(encoding="utf-8"))
    total_steps = args.steps if args.steps > 0 else (4 if args.mode == "pass1" else 8)

    if args.width % 32 != 0 or args.height % 32 != 0:
        print("[FAIL] width 和 height 必须是 32 的倍数")
        return 1

    try:
        ok = check_server(server, template)
        if not ok:
            return 1
    except Exception as e:
        print(f"[FAIL] 无法连接 {server}: {e}")
        return 1

    items = load_items(args.episode, args.shots)
    if args.limit > 0:
        items = items[: args.limit]
    print(f"待处理镜头: {len(items)} 镜 | 模式: {args.mode} | 一采尺寸: {args.width}x{args.height} | 步数: {total_steps}")

    if args.check:
        for it in items:
            frames = align_h3_frames(it["generate_duration"], min_frames=args.min_frames)
            print(f"  - {it['episode']} {it['shot']}: {it['generate_duration']}s -> {frames}f ({frames/24:.3f}s) | {it['first_frame']}")
        return 0

    client_id = uuid.uuid4().hex
    csv_updates: dict[tuple[str, str], tuple[str, str]] = {}

    for idx, it in enumerate(items, 1):
        ep, shot = it["episode"], it["shot"]
        out_mp4 = OUT_DIR / args.mode / ep / f"{shot}.mp4"
        if out_mp4.exists() and not args.force:
            print(f"[{idx}/{len(items)}] [跳过] 已存在 {out_mp4}")
            continue

        frame_path = BASE / it["first_frame"]
        if not frame_path.exists():
            print(f"[{idx}/{len(items)}] [跳过] 缺首帧 {frame_path}")
            continue

        frames = align_h3_frames(it["generate_duration"], min_frames=args.min_frames)
        seed = args.seed if args.seed >= 0 else random.randint(1, 2**31 - 1)
        print(f"[{idx}/{len(items)}] {ep} {shot} | {frames}帧 ({frames/24:.2f}s) | seed={seed} | 上传首帧...")

        try:
            uploaded = upload_image(server, frame_path)
            graph = build_prompt_graph(
                template,
                mode=args.mode,
                uploaded_image=uploaded,
                prompt_text=it["prompt"],
                width=args.width,
                height=args.height,
                length=frames,
                seed=seed,
                unet_name=args.unet,
                clip_name=args.clip,
                steps=total_steps,
                pass1_steps=args.pass1_steps,
                scale=args.scale,
                prefix=f"h3_xuzhou/{args.mode}/{ep}/{shot}",
            )
            t0 = time.time()
            queued = http_json(f"{server}/prompt", {"prompt": graph, "client_id": client_id}, timeout=30)
            prompt_id = queued["prompt_id"]
            print(f"  已入队 prompt_id={prompt_id}，等待生成...")

            hist = wait_for_result(server, prompt_id, args.poll_interval, args.timeout)
            vid_info = pick_output_video(hist, args.mode)
            download_file(server, vid_info, out_mp4)
            elapsed = time.time() - t0

            meta_path = out_mp4.with_suffix(".json")
            meta_path.write_text(
                json.dumps(
                    {
                        "episode": ep,
                        "shot": shot,
                        "mode": args.mode,
                        "width": args.width,
                        "height": args.height,
                        "frames": frames,
                        "seed": seed,
                        "unet": args.unet,
                        "steps": total_steps,
                        "prompt_id": prompt_id,
                        "elapsed_sec": round(elapsed, 1),
                        "remote_file": vid_info,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            csv_updates[(ep, shot)] = ("已生成", f"{args.mode} {args.width}x{args.height} seed={seed} ({elapsed:.0f}s)")
            update_csv(csv_updates)
            csv_updates.clear()
            print(f"  [完成] {out_mp4}（耗时 {elapsed:.1f}s）")
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            print(f"  [失败] HTTP {e.code}: {err_body}")
            csv_updates[(ep, shot)] = ("失败", f"HTTP {e.code}")
            update_csv(csv_updates)
            csv_updates.clear()
        except Exception as e:
            print(f"  [失败] {e}")
            csv_updates[(ep, shot)] = ("失败", str(e)[:120])
            update_csv(csv_updates)
            csv_updates.clear()

    return 0


if __name__ == "__main__":
    sys.exit(main())
