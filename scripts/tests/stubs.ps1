# Runs a command line of test_update.py in Windows PowerShell with Task Scheduler's commands replaced by fake_service.py.
# A function is found before a module's command, so the script under test cannot reach the real ones; the task's name is
# also one no machine has.
param([string]$CommandFile)
$ErrorActionPreference = 'Stop'

function global:Invoke-FakeService {
    param([string]$Action, [string]$TaskName)
    & $env:FAKE_PYTHON $env:FAKE_SERVICE $Action $TaskName
    if ($LASTEXITCODE -ne 0) { throw "$Action of the task $TaskName failed" }
}
function global:Enable-ScheduledTask { param([string]$TaskName) Invoke-FakeService enable $TaskName }
function global:Disable-ScheduledTask { param([string]$TaskName) Invoke-FakeService disable $TaskName }
function global:Start-ScheduledTask { param([string]$TaskName) Invoke-FakeService start $TaskName }
function global:Stop-ScheduledTask { param([string]$TaskName) Invoke-FakeService stop $TaskName }
function global:Get-ScheduledTask {
    param([string]$TaskName)
    if ($TaskName -ne $env:FAKE_SERVICE_NAME) { throw "no task $TaskName" }
    $on = -not (Test-Path (Join-Path $env:FAKE_SERVICE_DIR 'off'))
    [pscustomobject]@{ State = 'Ready'; Settings = [pscustomobject]@{ Enabled = $on } }
}
function global:Register-ScheduledTask { throw 'not in a test' }
function global:Unregister-ScheduledTask { throw 'not in a test' }

# The failures a test can ask for, which no release file can cause.
if ($env:FAKE_GIT_FAIL) {
    function global:git {
        if ($args[0] -eq 'checkout' -and ($env:FAKE_GIT_FAIL -eq 'always' -or $args -contains $env:FAKE_GIT_FAIL)) {
            # As a checkout that dies halfway: a file of the new version is there, and git does not know it.
            Set-Content 'backend/src/recipeasy/db/migrations/0002_new.sql' '-- half a checkout'
            cmd /c exit 1
            return
        }
        & $env:REAL_GIT @args
    }
}
if ($env:FAKE_UV_FAIL) {
    function global:uv { cmd /c exit 1 }
}
if ($env:FAKE_UV_LOSES_WEB_APP) {
    function global:uv {
        Remove-Item -Recurse -Force '..\web\dist.new' -ErrorAction SilentlyContinue
        & $env:REAL_UV @args
    }
}

$global:LASTEXITCODE = 0
& $CommandFile
exit $LASTEXITCODE
