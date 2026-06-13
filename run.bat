@echo off
chcp 65001 >nul
cd /d %~dp0
echo ========================================
echo  飞行棋骰子工具 - 还原版
echo ========================================
echo.
echo 检查 Python...
where python >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python,请先安装 Python 3.14
    echo 下载: https://www.python.org/downloads/
    pause
    exit /b 1
)

echo 检查依赖...
python -c "import mitmproxy, PIL, win32api" 2>nul
if errorlevel 1 (
    echo 正在安装依赖(首次运行)...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败
        pause
        exit /b 1
    )
)

echo.
echo 启动飞行棋骰子工具(需要管理员权限以加载 WinDivert)...
echo.
python main.py
pause
