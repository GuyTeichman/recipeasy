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
# At start-up, and every 5 minutes after registering: Task Scheduler restarts a task that fails to launch, not a
# server that exits later, so the repeat brings a crashed server back. One that is running is left alone
# (MultipleInstances IgnoreNew); scripts/update.ps1 disables the task while it updates.
$trigger = @(
    New-ScheduledTaskTrigger -AtStartup
    New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
# No time limit (the default stops a task after 3 days); retry a failed launch; normal priority (a task's
# default, 7, is below normal, with low I/O priority); start on battery too.
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -Priority 5 `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
    -Settings $settings -Description 'Recipeasy recipe database (docs/deploy.md)' -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Registered and started the $TaskName task, running $python -m recipeasy in $repo."
Write-Host 'It starts with Windows. Check it: Invoke-RestMethod http://127.0.0.1:<port>/api/health'
