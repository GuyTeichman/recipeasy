# Run Recipeasy on Windows as a scheduled task that starts with the PC, before anyone signs in. See docs/deploy.md.
#
# Run once, from an elevated PowerShell (registering a task that runs without a sign-in needs it), after
# `uv sync` in backend/:
#   powershell -ExecutionPolicy Bypass -File scripts\install-windows-task.ps1
# Run it again after moving the checkout. -Remove unregisters the task.
#
# The task runs as you, without storing your password (S4U), so it can read the drives you can, but not network
# shares: put RECIPEASY_BACKUP_DIR on a local drive (docs/backup.md). Settings come from the checkout's .env.
param(
    [string]$TaskName = 'Recipeasy',
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed the $TaskName task."
    return
}

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
# The checkout's own environment, so the task needs no uv at run time. Stopping the task stops the server too
# (the venv launcher ends its Python with it); scripts/update.ps1 relies on that.
$python = Join-Path $repo 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "No environment at $python. Run 'uv sync' in $repo\backend first."
}

$action = New-ScheduledTaskAction -Execute $python -Argument '-m recipeasy' -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
# No time limit (the default stops a task after 3 days); restart a crashed server; start on battery too.
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
    -Settings $settings -Description 'Recipeasy recipe database (docs/deploy.md)' -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Registered and started the $TaskName task, running $python -m recipeasy in $repo."
Write-Host 'It starts with Windows. Check it: Invoke-RestMethod http://127.0.0.1:<port>/api/health'
