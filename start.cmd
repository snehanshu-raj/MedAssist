@echo off
REM Runs start.ps1 without needing to change the machine's execution policy.
REM Windows PowerShell defaults to Restricted, which blocks local .ps1 files;
REM -ExecutionPolicy Bypass applies to this one process only.
REM Any arguments are passed straight through, e.g.  start.cmd -Setup -Seed
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
