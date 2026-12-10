# 工程放 Mac、调用 Win 跑 H3 操作指南

本目录已准备好「Mac 主控工程 + Win 算力节点」跨机流水线。把整个 `全16集_文案与分镜定稿` 工程拷贝到 Mac 后，即可按下面步骤让 Mac 上的 AI 或命令行直接调用 Win 端的 RTX 3050 Ti（8GB）生成视频。

---

## 1. 已添加的文件清单

| 文件 | 作用 |
|---|---|
| `win_配置防火墙_管理员运行.bat` | **在 Win 上右键「以管理员身份运行」一次**，放行局域网 TCP `8188` 端口 |
| `win_启动H3局域网服务.bat` | 在 Win 上直接以局域网模式启动 ComfyUI（`0.0.0.0:8188` + SageAttention） |
| `workflows/h3_i2va_8g_pass1_api.json` | 8GB 显存优化版 **一采直出（I2VA）API 模板** |
| `workflows/h3_i2va_8g_2pass_api.json` | 8GB 显存优化版 **一采 + 二采潜空间放大（1.5×）API 模板** |
| `h3_远程批量生成.py` | 零依赖 Python 调度脚本（读取 `prompts.jsonl` → 上传首帧 → 提交排队 → 拉回 `.mp4` → 更新 `镜头表.csv`） |

同时已更新 `D:\AIPro\ComfyUI-aki-v1.4\.launcher\preference.json`，在 `extra_args` 中加入 `--listen 0.0.0.0 --enable-cors-header *`。

---

## 2. Win 端一次性准备

1. 右键 `win_配置防火墙_管理员运行.bat` → **以管理员身份运行**（只放行专用/域网络 8188 端口，不开放公网）。
2. 确保 ComfyUI 以 `--listen 0.0.0.0` 运行（可重启启动器，或直接双击 `win_启动H3局域网服务.bat`）。
3. 建议关闭 Win 自动休眠与无关高内存程序（本机 24GB 物理内存跑 H3 需频繁与显存交换）。

---

## 3. Mac 端验证与批量调用

把工程放到 Mac 后，进入 `AI视频/` 目录执行：

```bash
# 1）检查局域网连通性与模板节点（不会触发生成）
python3 h3_远程批量生成.py --server http://192.168.1.96:8188 --check

# 2）试跑 30秒预告 第 T01 镜（一采快速版，352x608，4步）
python3 h3_远程批量生成.py --server http://192.168.1.96:8188 --episode 30秒预告 --shots T01

# 3）确认效果后，跑一采+二采放大（352x608 -> 1.5x）
python3 h3_远程批量生成.py --server http://192.168.1.96:8188 --mode 2pass --episode 30秒预告 --shots T01

# 4）批量跑完整 30秒预告（自动跳过已生成镜头，断点续跑）
python3 h3_远程批量生成.py --server http://192.168.1.96:8188 --episode 30秒预告
```

生成结果会自动下载到 Mac 本地的 `AI视频/成片/<模式>/<集>/<镜号>.mp4`（附带同名的 `.json` 参数与种子记录），并同步写入 `镜头表.csv`。

### 常用可调参数
- `--unet DasiwaMinimaxH3_dasiwaHybridV2_int8.safetensors`：切换为混合版大模型（默认使用更轻量的 `minimax_h3_fl2va_pruned_w4a8_mixed.safetensors`）
- `--width 448 --height 800`：提高一采分辨率（必须是 32 的倍数；若显存吃紧改回默认 `352 608`）
- `--min-frames 124`：将 4 秒短镜强制拉齐到模型最小训练帧数 `124` 帧（5.17 秒）
- `--seed 123456`：固定随机种子复现同一镜
