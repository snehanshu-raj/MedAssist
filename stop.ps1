<#
    MedAssist AI - stop both servers.

        .\stop.ps1              stop backend (8000) and frontend (5173)
        .\stop.ps1 -Port 8000   stop just one

    Works however they were started: their own window, a background shell, or
    an orphaned process still holding the port.

    NOTE: keep this file pure ASCII. Windows PowerShell 5.1 reads .ps1 as ANSI
    unless the file has a UTF-8 BOM, so smart quotes and dashes break parsing.
#>
param(
    [int[]]$Port = @(8000, 5173)
)

$stopped = 0

foreach ($p in $Port) {
    $conns = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue
    if (-not $conns) {
        Write-Host "  port $p - nothing listening" -ForegroundColor DarkGray
        continue
    }

    # $pid is a read-only automatic variable in PowerShell, so use another name.
    foreach ($procId in ($conns.OwningProcess | Select-Object -Unique)) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if (-not $proc) { continue }
        try {
            Stop-Process -Id $procId -Force -ErrorAction Stop
            Write-Host "  port $p - stopped $($proc.ProcessName) (PID $procId)" -ForegroundColor Green
            $stopped++
        } catch {
            Write-Host "  port $p - could not stop PID $procId : $_" -ForegroundColor Red
        }
    }
}

Write-Host ""
if ($stopped -eq 0) {
    Write-Host "Nothing was running." -ForegroundColor DarkGray
} else {
    Write-Host "Stopped $stopped process(es). Run .\start.cmd to bring MedAssist back up."
}
