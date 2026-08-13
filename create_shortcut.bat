@echo off
chcp 65001 >nul
echo ========================================
echo  PiGate — 创建桌面快捷方式
echo ========================================
echo.

set "SCRIPT_DIR=%~dp0"
set "DESKTOP=%USERPROFILE%\Desktop"
set "SHORTCUT=%DESKTOP%\PiGate.lnk"
set "PS_FILE=%SCRIPT_DIR%start_pigate.ps1"

:: 创建快捷方式（用 PowerShell）
powershell -Command ^
    $ws = New-Object -ComObject WScript.Shell; ^
    $s = $ws.CreateShortcut('%SHORTCUT%'); ^
    $s.TargetPath = 'powershell.exe'; ^
    $s.Arguments = '-WindowStyle Hidden -File "%PS_FILE%" -Silent'; ^
    $s.WorkingDirectory = '%SCRIPT_DIR%'; ^
    $s.Description = 'PiGate - Mobile Pi Remote Control'; ^
    $s.Save()

if exist "%SHORTCUT%" (
    echo [OK] 快捷方式已创建到桌面:
    echo      %SHORTCUT%
    echo.
    echo 双击桌面的 PiGate 快捷方式即可启动
    echo 启动后打开 http://localhost:8787
) else (
    echo [失败] 创建失败
)

pause