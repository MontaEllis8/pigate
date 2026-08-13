@echo off
chcp 65001 >nul
title PiGate Server

echo ========================================
echo   PiGate v2 — 启动脚本
echo ========================================
echo.

:: 切换到项目目录
cd /d "%~dp0..\"

:: 检查前端是否需要构建
if not exist "frontend\dist\index.html" (
    echo [1/3] 构建前端...
    cd frontend
    call npm run build
    if %errorlevel% neq 0 (
        echo [失败] 前端构建出错
        pause
        exit /b 1
    )
    cd ..
) else (
    echo [1/3] 前端已构建，跳过
)

:: 杀掉旧的 PiGate 进程
echo [2/3] 清理旧进程...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :8787') do (
    if not "%%a"=="" (
        taskkill /f /pid %%a >nul 2>&1
    )
)

:: 启动服务器
echo [3/3] 启动 PiGate 服务器...
cd server
start "PiGate" cmd /c "PYTHONIOENCODING=utf-8 python web.py"

:: 等待服务就绪
echo.
echo 等待服务启动...
timeout /t 5 /nobreak >nul

:: 验证
curl -s http://localhost:8787/health >nul 2>&1
if %errorlevel% equ 0 (
    echo.
    echo ========================================
    echo   PiGate 已启动！
    echo   打开 http://localhost:8787
    echo ========================================
) else (
    echo [警告] 服务可能未正常启动，请检查 server 窗口
)

echo.
echo 按任意键关闭此窗口（服务仍在后台运行）
pause >nul