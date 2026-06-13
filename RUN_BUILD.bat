@echo off
REM 强制用 cmd.exe 跑 BUILD_WIN.bat (避开 PowerShell 兼容坑)
cmd /c "%~dp0BUILD_WIN.bat"
