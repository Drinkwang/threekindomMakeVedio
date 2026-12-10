@echo off
chcp 65001 >nul
echo ============================================
echo   配置 Windows 防火墙：放行 ComfyUI (8188)
echo ============================================
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 请右键本文件，选择「以管理员身份运行」！
    pause
    exit /b 1
)

netsh advfirewall firewall delete rule name="ComfyUI-H3-8188" >nul 2>&1
netsh advfirewall firewall add rule name="ComfyUI-H3-8188" dir=in action=allow protocol=TCP localport=8188 profile=private,domain enable=yes

if %errorlevel% equ 0 (
    echo [成功] 已放行专用/域网络 TCP 8188 端口（仅限局域网，不开放公网配置）。
    echo Mac 端测试地址: http://192.168.1.96:8188/system_stats
) else (
    echo [失败] 添加防火墙规则失败，错误码 %errorlevel%。
)
pause
