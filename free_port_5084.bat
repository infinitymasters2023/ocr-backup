@echo off
REM Free TCP port 5084 (stops the process that is LISTENING on it — usually old uvicorn/python).
echo Freeing port 5084...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$c = Get-NetTCPConnection -LocalPort 5084 -State Listen -ErrorAction SilentlyContinue; ^
   if (-not $c) { Write-Host 'Nothing is listening on 5084.'; exit 0 }; ^
   $c | ForEach-Object { Write-Host ('Stopping PID ' + $_.OwningProcess); Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
echo Done. Run start_server.bat or: ..\venv\Scripts\python.exe run.py
pause
