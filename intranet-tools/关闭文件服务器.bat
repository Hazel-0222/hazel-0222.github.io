@echo off
rem ============================================================
rem 内网文件共享网页 - 关闭脚本
rem 逻辑: 用 netstat 找监听 8000 端口的 PID,逐个 taskkill
rem 注意: 本文件必须保存为 GBK(ANSI) 编码;在 if(...) 块内
rem        echo 的文字不能含半角括号 ),否则 cmd 会报 "此时不应有"
rem ============================================================
chcp 936 >nul
title 关闭内网文件服务器
echo ============================================
echo   关闭文件服务器网页 -- 端口 8000
echo ============================================
echo.
set FOUND=0
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8000" ^| findstr "LISTENING"') do (
    set FOUND=1
    echo   正在结束进程 PID %%P ...
    taskkill /F /PID %%P >nul 2>&1
)
echo.
if "%FOUND%"=="0" (
    echo 未发现运行中的文件服务器，端口 8000 没有监听。
    echo 可能服务器已经关闭。
) else (
    echo 完成，文件服务器已关闭，相关网页无法访问。
)
echo.
echo 需要再次启动时，双击运行：
echo   serve.py 同目录下的 启动网页.bat
echo 开机自启任务会自动拉起，无需手动操作。
echo.
timeout /t 3 /nobreak >nul 2>&1