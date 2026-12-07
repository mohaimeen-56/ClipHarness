# Starts the ClipHarness dashboard (http://127.0.0.1:8765) hidden, every time you log in to Windows.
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
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "ClipHarness local dashboard on http://127.0.0.1:$Port (read-only)" -Force | Out-Null
Write-Host "Registered '$TaskName': dashboard starts at logon on http://127.0.0.1:$Port"
