# Starts the ClipHarness dashboard (http://127.0.0.1:8765) hidden, every time you log in to Windows,
# and relaunches it within 5 minutes if it was killed (sleep, shutdown, crash). IgnoreNew keeps one copy.
# Run once:  powershell -ExecutionPolicy Bypass -File scripts\register_dashboard.ps1
# Remove:    Unregister-ScheduledTask -TaskName ClipHarnessDashboard -Confirm:$false
param(
    [int]$Port = 8765,
    [string]$TaskName = "ClipHarnessDashboard"
)

$root = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python).Source
$pythonw = Join-Path (Split-Path -Parent $python) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = $python }   # fall back to python.exe (shows a console)

$action = New-ScheduledTaskAction -Execute $pythonw `
    -Argument "-m clipharness dashboard --no-browser --port $Port" -WorkingDirectory $root
$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
# 2026-12-07: the process was killed on Nov 27 and Task Scheduler never restarts a killed task, so the
# dashboard stayed down until the next logon. A 5-minute repeat brings it back; while it runs, IgnoreNew
# makes each repeat a no-op.
$watchdog = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$trigger = @($atLogon, $watchdog)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "ClipHarness local dashboard on http://127.0.0.1:$Port (read-only)" -Force | Out-Null
Write-Host "Registered '$TaskName': dashboard starts at logon and is relaunched within 5 min on http://127.0.0.1:$Port"
