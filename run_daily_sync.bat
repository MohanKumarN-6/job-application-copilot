@echo off
cd /d C:\Users\MOHAN\job-application-copilot
if not exist logs mkdir logs
python src\fetcher.py >> logs\daily_sync.log 2>&1