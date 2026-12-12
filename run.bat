@echo off
cd /d "%~dp0"
if not exist .env (copy env.example .env & notepad .env)
if not exist venv python -m venv venv
call venv\Scripts\activate
pip install -q -r requirements.txt
if not exist token.json python auth.py
python bot.py
pause
