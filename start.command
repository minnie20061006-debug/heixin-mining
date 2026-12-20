#!/bin/bash
set -e
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  echo '找不到 Python 3。請先安裝 Python 3.10 以上。'; read -r -p '按 Enter 結束'; exit 1
fi
python3 -c 'import sys; assert sys.version_info >= (3,10), "需要 Python 3.10 以上"'
if [ ! -d .venv ]; then python3 -m venv .venv; fi
source .venv/bin/activate
if [ ! -f .env ]; then python configure.py; fi
if ! python -c 'import discord, psycopg, dotenv' >/dev/null 2>&1; then
  python -m pip install -r requirements.txt
fi
python main.py
