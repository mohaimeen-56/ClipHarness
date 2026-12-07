# Registers a Windows scheduled task that runs `python -m clipharness tick` every N minutes.
# Run once:  powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1
# Remove:    Unregister-ScheduledTask -TaskName ClipHarness -Confirm:$false
param(
    [int]$EveryMinutes = 30,
    [string]$Python = (Get-Command python).Source,
    [string]$TaskName = "ClipHarness"
)

$root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $root "config.yaml"))) {
    Write-Error "config.yaml not found in $root. Run: python -m clipharness init"
    exit 1
}

$action = New-ScheduledTaskAction -Execute $Python -Argument "-m clipharness tick" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 6) -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "ClipHarness: harvest gameplay, render Shorts, upload on schedule" -Force | Out-Null
Write-Host "Registered '$TaskName': every $EveryMinutes min in $root (logs in logs\clipharness.log)."
