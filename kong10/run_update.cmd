@echo off
chcp 65001 >nul
cd /d "C:\Users\22213\Desktop\etf-t0-backtest\site\kong10"

REM NOTE: keep this file ASCII-only. Non-ASCII comments get split by cmd.
REM %date% contains a space on zh-CN systems, so it must stay inside quotes.
echo "================ %date% %time% ================" >> update.log

REM step 1: read real fills from THS (needs the trading client running)
python collect.py >> update.log 2>&1
set RC1=%errorlevel%
echo "collect exit=%RC1%" >> update.log

REM step 2: refresh the price model (network only, no THS needed)
python update.py --push >> update.log 2>&1
set RC2=%errorlevel%
echo "update exit=%RC2%" >> update.log

if not "%RC1%"=="0" exit /b %RC1%
exit /b %RC2%
