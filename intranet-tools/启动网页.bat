@echo off
rem ============================================================
rem 内网文件共享网页 - 静默启动脚本
rem 用法: 放到 serve.py 同目录,双击即可(无控制台窗口)
rem 注意: 本文件须保存为 GBK(ANSI) 编码,cmd 才会按系统码页正确解析中文
rem        (UTF-8 保存会造成中文字符乱码导致命令解析失败)
rem 在另一台电脑复用时,把下面 PYW 修改成那台机的 pythonw.exe 路径
rem ============================================================
cd /d "%~dp0"
set "PYW=C:\<USER>\AppData\Local\Programs\Python\Python310\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0serve.py"
) else (
    title 启动内网文件服务器
    echo 未找到 pythonw，请把上面 PYW 改成这台机的 pythonw.exe 路径后重跑。
    pause
)