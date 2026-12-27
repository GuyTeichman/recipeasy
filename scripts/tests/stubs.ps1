# Runs a command line of test_update.py in Windows PowerShell with Task Scheduler's commands replaced by fake_service.py.
# A function is found before a module's command, so the script under test cannot reach the real ones; the task's name is
# also one no machine has.
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidOverwritingBuiltInCmdlets', '', Justification = 'The point.')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseOutputTypeCorrectly', '', Justification = 'Stand-ins.')]
param([string]$CommandFile)

# Like the real ones, functions of a module: these do not see a script's $ErrorActionPreference, and a failure is an error
# that only -ErrorAction Stop makes the caller stop at.
New-Module -Name FakeScheduledTasks {
    function Invoke-FakeService {
        param([string]$Action, [string]$TaskName)
        & $env:FAKE_PYTHON $env:FAKE_SERVICE $Action $TaskName
        $LASTEXITCODE -eq 0
    }
    function Enable-ScheduledTask {
        [CmdletBinding()] param([string]$TaskName)
        if (Invoke-FakeService enable $TaskName) { 'the task' } else { Write-Error "enable of the task $TaskName failed" }
    }
    function Disable-ScheduledTask {
        [CmdletBinding()] param([string]$TaskName)
        if (Invoke-FakeService disable $TaskName) { 'the task' } else { Write-Error "disable of the task $TaskName failed" }
    }
    function Start-ScheduledTask {
        [CmdletBinding()] param([string]$TaskName)
        if (-not (Invoke-FakeService start $TaskName)) { Write-Error "start of the task $TaskName failed" }
    }
    function Stop-ScheduledTask {
        [CmdletBinding()] param([string]$TaskName)
        if (-not (Invoke-FakeService stop $TaskName)) { Write-Error "stop of the task $TaskName failed" }
    }
    function Get-ScheduledTask {
        [CmdletBinding()] param([string]$TaskName)
        if ($TaskName -ne $env:FAKE_SERVICE_NAME) { Write-Error "no task $TaskName"; return }
        $on = -not (Test-Path (Join-Path $env:FAKE_SERVICE_DIR 'off'))
        # Task Scheduler may give the user as a bare number (SID) rather than a name.
        $user = if ($env:FAKE_TASK_USER_SID -like 'S-1-*') { $env:FAKE_TASK_USER_SID }
            elseif ($env:FAKE_TASK_USER_SID) { [Security.Principal.WindowsIdentity]::GetCurrent().User.Value }
            else { $env:USERNAME }
        [pscustomobject]@{ State = 'Ready'; Settings = [pscustomobject]@{ Enabled = $on }; Principal = [pscustomobject]@{ UserId = $user } }
    }
    function Register-ScheduledTask { throw 'not in a test' }
    function Unregister-ScheduledTask { throw 'not in a test' }
    Export-ModuleMember -Function *-ScheduledTask
} | Import-Module -Global
foreach ($verb in 'Enable', 'Disable', 'Start', 'Stop', 'Get', 'Register', 'Unregister') {
    if ((Get-Command "$verb-ScheduledTask").Source -ne 'FakeScheduledTasks') { throw "$verb-ScheduledTask is the real one" }
}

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
