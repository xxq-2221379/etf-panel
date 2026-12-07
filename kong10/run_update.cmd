@echo off
chcp 65001 >nul
cd /d "C:\Users\22213\Desktop\etf-t0-backtest\site\kong10"

REM NOTE: keep this file ASCII-only. Non-ASCII comments get split by cmd.
REM %date% contains a space on zh-CN systems, so it must stay inside quotes.
echo "================ %date% %time% ================" >> update.log

REM Only records real fills from THS: daily late-session buys / morning sells.
REM The price-model step was removed - the page no longer shows simulations.
"C:\Users\22213\AppData\Roaming\uv\python\cpython-3.12.14-windows-x86_64-none\python.exe" collect.py --push >> update.log 2>&1
set RC=%errorlevel%
echo "collect exit=%RC%" >> update.log
exit /b %RC%
