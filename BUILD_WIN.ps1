# 飞行棋v24 onefile - PowerShell 版 (win11 3.14.2 默认 shell)
# 用法: 右键 -> 用 PowerShell 运行
$ErrorActionPreference = "Stop"
chcp 65001 | Out-Null
Write-Host "=== [0/5] 设置清华 pip 源 ===" -ForegroundColor Cyan
python -m pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn
Write-Host ""
Write-Host "=== [1/5] 检查 Python ===" -ForegroundColor Cyan
python --version
Write-Host ""
Write-Host "=== [2/5] 装 pyinstaller (自动选 3.14 兼容版) ===" -ForegroundColor Cyan
python -m pip install --upgrade pip
python -m pip install pyinstaller
python -m pip install -r requirements.txt
Write-Host ""
Write-Host "=== [3/5] 清理旧产物 ===" -ForegroundColor Cyan
if (Test-Path build) { Remove-Item -Recurse -Force build }
if (Test-Path dist) { Remove-Item -Recurse -Force dist }
Write-Host ""
Write-Host "=== [4/5] 编 onefile ===" -ForegroundColor Cyan
python -m PyInstaller --noconfirm --onefile --windowed --name "feiqi_v24_onefile_v3" --add-data "proxy\addon_script.py;proxy" --collect-all mitmproxy --hidden-import=tkinter --hidden-import=PIL main.py
Write-Host ""
Write-Host "=== [5/5] 验证 ===" -ForegroundColor Cyan
$exe = "dist\feiqi_v24_onefile_v3.exe"
if (Test-Path $exe) {
  Write-Host "[OK] 产物: $exe" -ForegroundColor Green
  Get-Item $exe | Select-Object Name, Length, LastWriteTime
  Invoke-Item dist
} else {
  Write-Host "[X] 编译失败, 看上方红色报错" -ForegroundColor Red
  exit 1
}
Write-Host ""
Write-Host "=== 全部完成 ===" -ForegroundColor Green
Read-Host "按回车退出"
