@echo off
REM 飞行棋v24 onefile 重编脚本 - win11 / Python 3.14.2 / cmd.exe
REM 用法: cmd /c BUILD_WIN.bat   (不要直接双击, 双击会闪)
chcp 65001 >nul
echo === [0/5] 设置清华 pip 源 ===
python -m pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn
echo.
echo === [1/5] 检查 Python ===
python --version
if errorlevel 1 (echo [X] python 不在 PATH & pause & exit /b 1)
echo.
echo === [2/5] 装 pyinstaller (自动选 3.14 兼容版) ===
python -m pip install --upgrade pip
if errorlevel 1 goto fail
python -m pip install pyinstaller
if errorlevel 1 goto fail
python -m pip install -r requirements.txt
if errorlevel 1 echo [!] requirements 部分失败, 继续 (pywin32 可选)
echo.
echo === [3/5] 清理旧产物 ===
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
echo.
echo === [4/5] 编 onefile (单行, 不用 ^ 续行, 避开 PowerShell 兼容坑) ===
python -m PyInstaller --noconfirm --onefile --windowed --name "feiqi_v24_onefile_v3" --add-data "proxy\addon_script.py;proxy" --collect-all mitmproxy --hidden-import=tkinter --hidden-import=PIL main.py
if errorlevel 1 goto fail
echo.
echo === [5/5] 验证 ===
if exist "dist\feiqi_v24_onefile_v3.exe" (
  echo [OK] 产物: dist\feiqi_v24_onefile_v3.exe
  dir "dist\feiqi_v24_onefile_v3.exe"
  explorer dist
) else (
  echo [X] 编译失败, 看上方红色报错
  goto fail
)
echo.
echo === 全部完成 ===
pause
exit /b 0
:fail
echo.
echo === [FAIL] 中断 ===
pause
exit /b 1
