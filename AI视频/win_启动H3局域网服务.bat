@echo off
chcp 65001 >nul
cd /d "D:\AIPro\ComfyUI-aki-v1.4"
echo 启动 ComfyUI H3 局域网算力服务 (0.0.0.0:8188)...
"D:\AIPro\ComfyUI-aki-v1.4\python\python.exe" main.py --listen 0.0.0.0 --port 8188 --enable-cors-header * --preview-method auto --use-sage-attention --cuda-malloc --enable-manager
pause
