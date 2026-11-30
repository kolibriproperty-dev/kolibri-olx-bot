@echo off
chcp 65001 >nul
REM === Вставте свої дані між лапками ===
set "TELEGRAM_BOT_TOKEN=ВСТАВТЕ_ТОКЕН"
set "TELEGRAM_CHAT_ID=ВСТАВТЕ_CHAT_ID"
set PYTHONIOENCODING=utf-8

cd /d "%~dp0"
:loop
echo [%date% %time%] Перевіряю OLX...
python olx_bot.py
echo Наступна перевірка через 15 хвилин. Не закривайте це вікно.
timeout /t 900 /nobreak >nul
goto loop
