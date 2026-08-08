@echo off
REM Runs stop.ps1 without needing to change the machine's execution policy.
REM Windows PowerShell defaults to Restricted, which blocks local .ps1 files;
REM -ExecutionPolicy Bypass applies to this one process only.
REM Any arguments are passed straight through, e.g.  stop.cmd -Port 8000
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1" %*
