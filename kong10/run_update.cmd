@echo off
chcp 65001 >nul
cd /d "C:\Users\22213\Desktop\etf-t0-backtest\site\kong10"
echo ================ %date% %time% ================>> update.log
python update.py --push >> update.log 2>&1
set RC=%errorlevel%
echo exit=%RC%>> update.log
