# Update Recipeasy on Windows to a release, and restart its scheduled task. See docs/deploy.md.
#
#   powershell -ExecutionPolicy Bypass -File scripts\update.ps1            # the newest release
#   powershell -ExecutionPolicy Bypass -File scripts\update.ps1 v0.2.0     # a given one
#
# Run it from an elevated PowerShell (the task runs without a sign-in, and only an administrator can stop it).
# Pulls only: it fetches the tag from GitHub and the release's built web app, so the PC needs no inbound access and
# no Node. It backs up first (when RECIPEASY_BACKUP_DIR is set), because the new version may migrate the database
# on start-up and an older version cannot open a migrated one. The data dir itself is never touched.
#
# What a failure leaves (docs/deploy.md, "If an update goes wrong"): until the new version is first started, the database
# is as it was, so the previous version, code and web app together, is put back and started. From then on the new
# version may have migrated the database, so the previous one is never started: the new one is left on, and the last
# lines say how to go back with the backup.
#
# PowerShell reads all of a script before running it, so the checkout below may replace this file. Keep it ASCII:
# Windows PowerShell 5.1 reads a file with no byte order mark in the system's old code page.
param(
    [string]$Tag = '',
    [string]$TaskName = 'Recipeasy',
    [string]$Releases = 'https://github.com/GuyTeichman/recipeasy/releases/download',
    # How long the server may take to answer: its first start may migrate the database and rebuild the search rows.
    [int]$WaitSeconds = 60
)
$ErrorActionPreference = 'Stop'
# Native commands (git, uv) report failure by exit code, which PowerShell 5.1 does not turn into an error.
function Invoke-Checked {
    param([scriptblock]$Command, [string]$What)
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)" }
}

# All or nothing. Move-Item, when a file in the folder is open, copies what it can and deletes what it can instead.
function Move-Folder {
    param([string]$From, [string]$To)
    [IO.Directory]::Move($From, $To)
}

function Test-Listening {
    [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

function Test-Answering {
    param([int]$Seconds)
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ($true) {
        try {
            try {
                Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/health" -TimeoutSec 2 | Out-Null
            } catch {
                # The mkcert fallback serves HTTPS only; mkcert -install made this machine trust its certificate.
                Invoke-RestMethod -Uri "https://localhost:$port/api/health" -TimeoutSec 2 | Out-Null
            }
            return $true
        } catch {
            if ((Get-Date) -ge $deadline) { return $false }
            Start-Sleep -Seconds 1
        }
    }
}

# Every call to Task Scheduler says -ErrorAction Stop: its commands are functions of a module, which take the setting
# above from the console the script was started in, not from the script.
function Start-Server {
    Enable-ScheduledTask -TaskName $TaskName -ErrorAction Stop | Out-Null
    Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
}

# Asked of an installed version itself, which knows every way .env may be written and what it accepts there. It only
# reads the settings, never the data. What it refuses is given by name: the library's own message quotes the values, and
# one may be a password or a key. No double quotes in it: PowerShell 5.1 drops them from a native command's arguments.
function Read-Setting {
    param([string]$Version)
    $ask = @'
import json
try:
    from recipeasy.config import Settings
    s = Settings()
    data = s.data_dir.resolve() if s.data_dir.is_symlink() or s.data_dir.is_junction() else s.data_dir
    print(json.dumps(dict(port=s.port, data_dir=str(data), backup_dir=str(s.backup_dir or str()))))
except Exception as e:
    wrong = []
    for one in e.errors(include_input=False, include_context=False) if hasattr(e, 'errors') else []:
        name = '_'.join(str(part) for part in one['loc']).upper()
        name = name if not name or name.startswith('RECIPEASY_') else 'RECIPEASY_' + name
        wrong.append(': '.join(part for part in (name, one['msg']) if part))
    print(json.dumps(dict(wrong=wrong or [type(e).__name__])))
'@
    $answer = Invoke-Checked { & (Join-Path $repo 'backend\.venv\Scripts\python.exe') -c $ask } "asking $Version for its settings"
    $found = $answer | ConvertFrom-Json
    if ($found.wrong) {
        throw "$Version does not accept the settings in $(Join-Path $repo '.env'):`n- $($found.wrong -join "`n- ")`nCorrect them, then run the update again."
    }
    $found
}

# git says it failed to replace a file another program holds open, but exits with 0 and leaves the old one in place.
function Assert-CheckedOut {
    param([string]$What)
    $wrong = git status --porcelain --untracked-files=no
    if ($LASTEXITCODE -ne 0 -or $wrong) { throw "git could not put all files of $What in place: $wrong" }
}

# The files one version has and another has not. Not those that only changed their case, which Windows takes for the same.
function Get-DroppedFile {
    param([string]$From, [string]$To)
    $kept = @(git ls-tree -r --name-only $To)
    git diff --name-only --no-renames --diff-filter=D $From $To | Where-Object { $kept -notcontains $_ }
}

# Removes files of the version that is going, which git leaves behind when one is held open or a checkout dies halfway: a
# migration among them would be run by the version that is coming. Only files by name, so none of the owner's own.
function Remove-DroppedFile {
    param([string[]]$Files)
    foreach ($file in $Files) {
        if ($file -and (Test-Path -LiteralPath $file)) { Remove-Item -LiteralPath $file -Force }
    }
}

# Which release a commit is, or '' if it is none.
function Get-ReleaseTag {
    param([string]$Commit)
    [string](git tag --points-at $Commit | Where-Object { $_ -match '^v\d+\.\d+\.\d+$' } | Select-Object -First 1)
}

# Puts the previous version's code and web app back, or throws. Its packages too, but only with a warning if that
# fails: they cannot harm the database, and the server is asked afterwards whether it answers.
function Undo-Install {
    git checkout --quiet --force --detach $previous
    if ($LASTEXITCODE -ne 0) {
        # A file held open cannot be rewritten, but may never have been changed: with the index back first, git leaves
        # the files that are right already alone.
        git reset --quiet $previous
        Invoke-Checked { git checkout --quiet --force --detach $previous } 'git checkout of the previous version'
    }
    Remove-DroppedFile $arriving
    Assert-CheckedOut 'the previous version'
    if ((Test-Path $dist) -and ((Test-Path $old) -or -not $hadDist)) { Move-Folder $dist $new }
    if (Test-Path $old) { Move-Folder $old $dist }
    try {
        Push-Location backend
        try { Invoke-Checked { uv sync --locked --no-dev --quiet } 'uv sync of the previous version' } finally { Pop-Location }
    } catch {
        Write-Host "update: $_"
    }
}

# A value as PowerShell takes it literally, whatever quotes are in it.
function Format-Literal { param([string]$Value) "'" + [Management.Automation.Language.CodeGeneration]::EscapeSingleQuotedStringContent($Value) + "'" }

# The way back, written before the new version first starts: one command to run instead of lines to paste, of which the
# next would run when one fails. It lies in the checkout, but git does not track it, so no checkout replaces it.
function Write-GoBack {
    $folder = Get-Item -LiteralPath $settings.data_dir
    $user = if ($task.Principal.UserId) { $task.Principal.UserId } else { "$env:USERDOMAIN\$env:USERNAME" }
    if ($user -match '^S-1-[\d-]+$') {
        # Task Scheduler may give the user by number, which icacls /setowner takes only with a star in front.
        try { $user = (New-Object Security.Principal.SecurityIdentifier $user).Translate([Security.Principal.NTAccount]).Value }
        catch { $user = "*$user" }
    }
    $values = [ordered]@{
        old = $from; oldCommit = $previous; new = $Tag; newCommit = [string](git rev-parse HEAD)
        repo = $repo; snapshot = $snapshot; data = $settings.data_dir; port = $settings.port
        # The restore of 0.7.1 and older leaves a folder only administrators can open, and the task runs without those
        # rights. So the folder gets back the access list it has now, and the user the task runs as.
        access = $folder.GetAccessControl('Access').GetSecurityDescriptorSddlForm('Access')
        user = $user
        taskName = $TaskName; releases = $Releases; waitSeconds = $WaitSeconds
        restores = if ($arriving -like "$migrations*") { 'yes' } else { '' }
    }
    $lines = @(
        "# Goes back from Recipeasy $Tag to $from, with the backup $(Split-Path -Leaf $snapshot) made just before that update."
        '# Written by scripts\update.ps1, which replaces it at the next update. Run it in an elevated PowerShell:'
        "#   $goBackCommand"
        'param([switch]$Yes)'
        foreach ($name in $values.Keys) { "`$$name = $(Format-Literal $values[$name])" }
        $goBackBody
    )
    # With a byte order mark, without which 5.1 misreads a path that is not ASCII.
    [IO.File]::WriteAllText($goBack, ($lines -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding $true))
}

$goBackBody = @'
$ErrorActionPreference = 'Stop'
$env:GIT_ASK_YESNO = 'false'
$state = 'Nothing was changed.'
$done = $false
$why = 'it was interrupted'
$restoring = $false
# What a run of this file got done, kept beside it by the backup's name, so that a run again goes on exactly from there.
$ledger = Join-Path $repo 'go-back.state'
function Test-Ledger {
    param([string]$Line)
    (Test-Path -LiteralPath $ledger) -and ([IO.File]::ReadAllLines($ledger, [Text.Encoding]::UTF8) -contains $Line)
}
function Add-Ledger { param([string]$Line) [IO.File]::AppendAllText($ledger, "$Line`r`n", (New-Object Text.UTF8Encoding $false)) }
# A restore cut short between its two renames leaves no data folder, and the one it replaced beside it.
function Get-Aside {
    $leaf = Split-Path -Leaf $data
    Get-ChildItem -LiteralPath (Split-Path -Parent $data) -Directory -Filter "$leaf.before-restore-*" -ErrorAction SilentlyContinue |
        Sort-Object Name | Select-Object -Last 1 -ExpandProperty FullName
}
function Assert-Done { param([string]$What) if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)" } }
function Test-Answering {
    foreach ($address in "http://127.0.0.1:$port", "https://localhost:$port") {
        try { Invoke-RestMethod -Uri "$address/api/health" -TimeoutSec 2 | Out-Null; return $true } catch { continue }
    }
    $false
}
try {
    Set-Location -LiteralPath $repo
    # A later update of the old version's may leave this file be: it names a backup that is no longer the one to use.
    if (Test-Ledger "used=$snapshot") { throw "this file has gone back once already. It is used up" }
    $head = git rev-parse HEAD
    Assert-Done 'git'
    if ($head -ne $newCommit -and $head -ne $oldCommit) {
        throw "this file goes back from $new to $old, and neither is installed. It is out of date"
    }
    # Once restored, the backup is no longer needed, and the old version's own backups may have cleaned it up.
    $restored = $restores -and (Test-Ledger "restored=$snapshot")
    if ($restores -and -not $restored -and -not (Test-Path -LiteralPath (Join-Path $snapshot 'MANIFEST.json'))) {
        throw "the backup is not at $snapshot. Its drive may not be connected; or $old has run again since, and then cleaned it up"
    }
    # The update moves dist.new into place last.
    $installed = $head -eq $oldCommit -and -not (git status --porcelain --untracked-files=no) -and
        (Test-Path web\dist\index.html) -and -not (Test-Path web\dist.new)
    Write-Host "This goes back from Recipeasy $new to $old."
    if ($restored) {
        Write-Host "The backup $(Split-Path -Leaf $snapshot) was restored by a run before, so it is not restored again."
    } elseif ($restores) {
        Write-Host "The data in $data is replaced by the backup $(Split-Path -Leaf $snapshot) (the time is UTC)."
        Write-Host 'What was saved after it is not in it. The folder it replaces is kept beside it.'
        if (-not (Test-Path -LiteralPath $data)) {
            # Only a restore this file began says where the folder went: an older one moved aside may be another's.
            if ((Test-Ledger "restoring=$snapshot") -and ($aside = Get-Aside)) {
                Write-Host "$data is not there: a restore before was cut short, and the folder it replaced is $aside."
            } else {
                Write-Host "$data is not there: the backup is restored in its place."
            }
        }
    }
    if ($restores -and -not $restored -and $installed -and (Get-ScheduledTask -TaskName $taskName).Settings.Enabled) {
        Write-Host "NOTE: $old is installed and its task is on, so this was done before. Going on would undo what was saved since."
    }
    if (-not $Yes -and (Read-Host 'Type yes to go on') -ne 'yes') { throw 'you did not type yes' }

    if (-not $installed) {
        $state = 'What the server is left with is said above.'
        if ($head -eq $oldCommit) {
            # Cut short before: from the start again, by the newer script, since the older one may start the server.
            git checkout --quiet --force --detach $newCommit
            Assert-Done "git checkout of $new"
        }
        & scripts\update.ps1 -Tag $old -TaskName $taskName -Releases $releases -WaitSeconds $waitSeconds
        # 3: installed, and off until its data is back.
        if ($LASTEXITCODE -ne $(if ($restores) { 3 } else { 0 })) { throw "$old was not installed, so nothing was restored" }
    }
    if ($restores) {
        Disable-ScheduledTask -TaskName $taskName -ErrorAction Stop | Out-Null
        Stop-ScheduledTask -TaskName $taskName -ErrorAction Stop
        $state = "Recipeasy $old is installed but STOPPED, and its task is off. The data folder is as it was."
        foreach ($i in 1..15) { if (Test-Answering) { Start-Sleep -Seconds 1 } else { break } }
        $isRestored = "Recipeasy $old is installed but STOPPED, and its task is off. The backup is restored, but the server may not be able to open it."
        if (-not $restored) {
            Add-Ledger "restoring=$snapshot"
            $restoring = $true
            & backend\.venv\Scripts\recipeasy-restore.exe $snapshot --data-dir $data --replace
            Assert-Done 'the restore'
            $restoring = $false
            $state = $isRestored
            Add-Ledger "restored=$snapshot"
        }
        $state = $isRestored
        icacls $data /setowner $user /T /C /Q | Out-Null
        Assert-Done "giving $data to $user"
        $folder = Get-Item -LiteralPath $data
        $rights = $folder.GetAccessControl('Access')
        $rights.SetSecurityDescriptorSddlForm($access, 'Access')
        $folder.SetAccessControl($rights)
    }
    $state = "Recipeasy $old is installed with its data, but its task could not be started."
    Enable-ScheduledTask -TaskName $taskName -ErrorAction Stop | Out-Null
    Start-ScheduledTask -TaskName $taskName -ErrorAction Stop
    $state = "Recipeasy $old is installed with its data and its task is on, but it does not answer on port $port. See $data\logs\recipeasy.log"
    $deadline = (Get-Date).AddSeconds($waitSeconds)
    while (-not (Test-Answering)) {
        if ((Get-Date) -ge $deadline) { throw "no answer within $waitSeconds seconds" }
        Start-Sleep -Seconds 1
    }
    $done = $true
    Write-Host "Recipeasy $old is running again on port $port."
    # Retired: a later update by the old version's script, which may not replace it, must not leave it to be run again.
    $marked = $true
    try { Add-Ledger "used=$snapshot" } catch { $marked = $false; Write-Host "WARNING: $ledger could not be written ($_)." }
    $used = Join-Path $repo "go-back.used-$((Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')).ps1"
    try {
        Move-Item -LiteralPath $PSCommandPath -Destination $used
        Write-Host "This file has done its work: it is now $(Split-Path -Leaf $used)."
        if (-not $marked) { Write-Host 'It is not marked as used, so delete it: it must not be run again.' }
    } catch {
        if ($marked) {
            Write-Host "WARNING: $PSCommandPath could not be renamed ($_); it is marked as used, so it will not run again."
        } else {
            Write-Host "WARNING: $PSCommandPath could not be renamed ($_) nor marked as used: delete it, it must not be run again."
        }
    }
} catch {
    $why = "$_"
} finally {
    if (-not $done) {
        Write-Host ''
        Write-Host "go-back: STOPPED: $why."
        if ($restoring -and -not (Test-Path -LiteralPath $data)) {
            $aside = Get-Aside
            $state = "Recipeasy $old is installed but STOPPED, and its task is off. The restore was cut short: $data is not there, and the folder it replaced is $aside."
        }
        Write-Host $state
        Write-Host 'Once the cause is put right, run the same command again: it goes on from where this is.'
    }
}
if (-not $done) { exit 1 }
'@

function Write-LogHint {
    if ($settings.data_dir) { Write-Host "What went wrong is at the end of $(Join-Path $settings.data_dir 'logs\recipeasy.log')" }
    Write-Host 'If the log says nothing of this start, open an ordinary PowerShell, not an elevated one, and see what this says:'
    Write-Host "  cd $(Format-Literal (Join-Path $repo 'backend')); uv run --no-dev recipeasy"
}

# After a failure (or Ctrl+C): leaves the server in the best state that is safe, and says which that is.
function Complete-FailedUpdate {
    param([string]$Why)
    Write-Host ''
    Write-Host "update: FAILED: $Why"
    if ($stage -eq 'started') {
        if (-not $startAsked) {
            try { Start-Server; $startAsked = $true } catch { Write-Host "update: $_" }
        }
        if ($startAsked) {
            Write-Host "Recipeasy $Tag is installed and its task is on, but it is not known to work. It may still be bringing the"
            Write-Host "database up to date: try http://127.0.0.1:$port again in a minute."
        } else {
            Write-Host "Recipeasy $Tag is installed but STOPPED: its task could not be started. To start it, as administrator:"
            Write-Host "  $taskOn"
        }
        Write-LogHint
        Write-Host 'The previous version was not started: it cannot open a database the new one may have changed.'
        if (-not $snapshot) {
            Write-Host 'There is no backup from before this update (RECIPEASY_BACKUP_DIR is not set), so do not go back to an older'
            Write-Host 'version: see "If an update goes wrong" in docs/deploy.md.'
            return
        }
        Write-Host "The backup made before this update: $snapshot"
        if (-not $goBackWritten) {
            Write-Host 'To go back to an earlier version, see "If an update goes wrong" in docs/deploy.md.'
            return
        }
        Write-Host "If it does not come up, go back to $from with that backup. In an elevated PowerShell (it asks before it starts):"
        Write-Host "  $goBackCommand"
        return
    }
    if ($stage -eq 'installing') {
        Write-Host "Going back to $(if ($from) { $from } else { $previous })."
        try {
            if ($goBackWritten) { Remove-Item -LiteralPath $goBack -ErrorAction SilentlyContinue }
            Undo-Install
        } catch {
            Write-Host "update: $_"
            Write-Host 'Recipeasy is STOPPED and its task is off: the previous version could not be put back, and starting a mix of'
            Write-Host 'two versions could harm the database. The database was not changed, so no backup needs restoring.'
            if ($snapshot) { Write-Host "The backup made before this update: $snapshot" }
            Write-Host 'Close whatever holds its files open, then in an elevated PowerShell:'
            Write-Host "  cd $(Format-Literal $repo)"
            Write-Host "  git checkout --force --detach $previous"
            foreach ($file in $arriving | Where-Object { $_ -like "$migrations*" -and (Test-Path -LiteralPath $_) }) {
                Write-Host "  Remove-Item -Force -ErrorAction SilentlyContinue $(Format-Literal $file)"
            }
            if (Test-Path $old) {
                if (Test-Path $dist) { Write-Host '  Remove-Item -Recurse -Force web\dist' }
                Write-Host '  Move-Item web\dist.old web\dist'
            }
            Write-Host '  cd backend; uv sync --locked --no-dev'
            Write-Host "  $taskOn"
            return
        }
    }
    Remove-Item -Recurse -Force $new -ErrorAction SilentlyContinue
    $version = if ($from) { "Recipeasy $from" } else { 'the version from before the update' }
    if ($stage -eq 'untouched') {
        Write-Host "Nothing was changed: $version is still installed, and the update did not stop it."
    } elseif (-not $wasOn) {
        # Perhaps because its database is a newer version's (going back, below), so it is not for the script to start.
        Write-Host "$version is installed, and its task is off, as it was before this update. To start it, as administrator:"
        Write-Host "  $taskOn"
    } else {
        try { Start-Server } catch { Write-Host "update: $_" }
        if (Test-Answering $WaitSeconds) {
            Write-Host "$version is running, as before the update."
        } else {
            Write-Host "$version is installed, but it does NOT answer on port $port. To start it, as administrator:"
            Write-Host "  $taskOn"
            Write-Host "If that does not help, run 'uv sync --locked --no-dev' in $(Join-Path $repo 'backend') and start it again."
            Write-LogHint
        }
    }
    Write-Host 'This run did not change the database, so it leaves nothing to restore.'
    if ($snapshot) { Write-Host "The backup made before this update: $snapshot" }
}

# git must fail, not wait for an answer while the server is down: about a file it cannot replace, or for a password.
$env:GIT_ASK_YESNO = 'false'
$env:GIT_TERMINAL_PROMPT = '0'
$env:GIT_ASKPASS = 'false'
$env:GCM_INTERACTIVE = 'never'
if (-not $env:GIT_SSH_COMMAND) { $env:GIT_SSH_COMMAND = 'ssh -oBatchMode=yes' }

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $repo
$package = 'backend/src/recipeasy'
$dist = Join-Path $repo 'web\dist'
$new = Join-Path $repo 'web\dist.new'
$old = Join-Path $repo 'web\dist.old'
$taskOn = "Enable-ScheduledTask -TaskName $TaskName; Start-ScheduledTask -TaskName $TaskName"
$migrations = "$package/db/migrations/"
$goBack = Join-Path $repo 'go-back.ps1'
$goBackCommand = "powershell -ExecutionPolicy Bypass -File $(Format-Literal $goBack)"
$goBackWritten = $false
$snapshot = ''
$from = ''
# Until a version has answered: the app's default port, and no folders.
$port = 8000
$settings = [pscustomobject]@{ data_dir = ''; backup_dir = '' }
# How far the update got, which is what decides what a failure may do:
#   untouched   nothing was changed
#   stopping    the task may be off, the installed version is whole
#   installing  the code, packages or web app may be the new version's; the database is not
#   started     the new version may have run, and migrated the database
$stage = 'untouched'
$mute = $false
$startAsked = $false
$finished = $false
$why = 'it was interrupted'
try {
    $previous = git rev-parse HEAD
    $from = Get-ReleaseTag $previous
    if (git status --porcelain --untracked-files=no) {
        throw 'the checkout has local changes; commit or discard them first'
    }
    Invoke-Checked { git fetch --tags --quiet origin } 'git fetch'
    if (-not $Tag) {
        # Releases only: a pre-release tag (v1.0.0-rc1) is never picked as the newest.
        $Tag = git tag --list 'v*.*.*' --sort=-v:refname | Where-Object { $_ -match '^v\d+\.\d+\.\d+$' } | Select-Object -First 1
    }
    git rev-parse -q --verify "refs/tags/$Tag^{commit}" | Out-Null
    if ($Tag -notmatch '^v\d+\.\d+\.\d+$' -or $LASTEXITCODE -ne 0) {
        throw "no release tag '$Tag'"
    }
    Write-Host "Updating to $Tag"
    # Found out now, not once the server is stopped.
    Get-Command uv | Out-Null
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    $wasOn = $task.Settings.Enabled -or $task.State -eq 'Running'
    $leaving = @(Get-DroppedFile $previous $Tag)
    $arriving = @(Get-DroppedFile $Tag $previous)
    $inTheWay = @($arriving | Where-Object { Test-Path -LiteralPath $_ })
    if ($inTheWay) {
        throw "$Tag brings files that are there already and not part of the installed version. Move them away: $inTheWay"
    }
    # A version without all the installed one's migrations cannot open its database.
    $goingBack = [bool]($leaving -like "$migrations*")
    git merge-base --is-ancestor $Tag $previous
    $older = $LASTEXITCODE -eq 0 -and (git rev-parse "$Tag^{commit}") -ne $previous
    try {
        $settings = Read-Setting 'The installed version'
        $port = $settings.port
    } catch {
        # Going back is the way out of a version that does not work, so it cannot need that version's help.
        if (-not ($goingBack -or $older)) { throw }
        $mute = $true
        Write-Host "WARNING: $_"
        Write-Host "WARNING: going back to $Tag without it, and without a new backup."
        # Only to see whether the server has stopped; the older version is asked for its own once it is there.
        $line = Select-String -Path (Join-Path $repo '.env') -Pattern '^RECIPEASY_PORT=["'']?(\d+)' -ErrorAction SilentlyContinue |
            Select-Object -Last 1
        if ($line) { $port = [int]$line.Matches[0].Groups[1].Value }
    }

    # Left by an update that was killed: the previous web app, which is the only one if there is no current one.
    if (Test-Path $old) {
        if (Test-Path $dist) { Remove-Item -Recurse -Force $old } else { Move-Folder $old $dist }
    }
    $hadDist = Test-Path $dist

    # The built web app, checked against the release's checksum, unpacked beside the current one.
    $archive = "recipeasy-web-$Tag.tar.gz"
    if (Test-Path $new) { Remove-Item -Recurse -Force $new }
    New-Item -ItemType Directory -Force $new | Out-Null
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest -UseBasicParsing -Uri "$Releases/$Tag/$archive" -OutFile (Join-Path $new $archive)
    Invoke-WebRequest -UseBasicParsing -Uri "$Releases/$Tag/$archive.sha256" -OutFile (Join-Path $new "$archive.sha256")
    $expected = ((Get-Content (Join-Path $new "$archive.sha256") -Raw).Trim() -split '\s+')[0]
    $actual = (Get-FileHash -Algorithm SHA256 (Join-Path $new $archive)).Hash
    if ($actual -ne $expected) { throw "$archive does not match its checksum" }
    # Windows' own tar: a GNU tar from Git's tools, if first on PATH, reads C:\... as a remote host.
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    # Run in the folder: it cannot open a path with letters the system's code page lacks.
    Push-Location $new
    try { Invoke-Checked { & $tar -xzf $archive } 'unpacking the web app' } finally { Pop-Location }
    Remove-Item (Join-Path $new $archive), (Join-Path $new "$archive.sha256")
    if (-not (Test-Path (Join-Path $new 'index.html'))) { throw "$archive holds no index.html" }

    # Backed up while the server still runs, so the (possibly slow) off-site upload adds no downtime; a save made in
    # the seconds after it is not in this snapshot. Exit code 2: no backup folder is set. Anything else that fails
    # stops the update before it changes anything, unless it goes back to an older version, which changes nothing in the
    # database: a version that cannot start may not be able to back up either.
    # One that refuses its settings cannot either, and would print their values.
    if (-not $mute) { & (Join-Path $repo 'backend\.venv\Scripts\recipeasy-backup.exe') }
    if ($mute) {
        # Said above.
    } elseif ($LASTEXITCODE -eq 0) {
        $snapshot = Join-Path $settings.backup_dir (Get-Content (Join-Path $settings.backup_dir 'latest.txt') -TotalCount 1)
    } elseif ($LASTEXITCODE -eq 2) {
        Write-Host 'WARNING: backups are off (RECIPEASY_BACKUP_DIR); updating without one.'
    } elseif ($goingBack -or $older) {
        Write-Host "WARNING: the backup failed; going back to $Tag without a new one."
    } else {
        throw 'the backup failed; not updating'
    }

    # The server must be stopped before uv sync: Windows will not replace files a running Python has open. Disabled
    # while updating, so its every-5-minutes restart trigger (install-windows-task.ps1) cannot start the old server
    # halfway through.
    $stage = 'stopping'
    Disable-ScheduledTask -TaskName $TaskName -ErrorAction Stop | Out-Null
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    foreach ($i in 1..15) {
        if (-not (Test-Listening)) { break }
        Start-Sleep -Seconds 1
    }
    if (Test-Listening) { throw "something still listens on port $port after stopping the $TaskName task" }

    $stage = 'installing'
    Invoke-Checked { git checkout --quiet --detach $Tag } 'git checkout'
    Assert-CheckedOut $Tag
    Remove-DroppedFile $leaving
    Push-Location backend
    try { Invoke-Checked { uv sync --locked --no-dev --quiet } 'uv sync' } finally { Pop-Location }
    # Found out while the previous version can still come back, not by a server that does not start.
    $accepted = Read-Setting "Recipeasy $Tag"
    if ($hadDist) { Move-Folder $dist $old }
    Move-Folder $new $dist

    $settings = $accepted
    if ($goingBack) {
        Remove-Item -Recurse -Force $old -ErrorAction SilentlyContinue
        Write-Host ''
        Write-Host "Recipeasy $Tag is installed but STOPPED, and its task is off: it cannot open the newer version's database."
        Write-Host 'It needs the backup from before the update. go-back.ps1 restores it, if that is what you are running or the'
        Write-Host 'update that failed told you to; else see "If an update goes wrong" in docs/deploy.md.'
        $finished = $true
        exit 3
    }

    if (-not $older) {
        # One for an earlier update would now be out of date.
        if (Test-Path -LiteralPath $goBack) { Remove-Item -LiteralPath $goBack }
        if ($snapshot -and $from -and $from -ne $Tag) {
            $goBackWritten = $true
            Write-GoBack
        }
    }

    # Set before the task is enabled, which alone may start the server. From here the previous version stays off.
    $stage = 'started'
    $port = $settings.port
    Remove-Item -Recurse -Force $old -ErrorAction SilentlyContinue
    Start-Server
    $startAsked = $true
    if (-not (Test-Answering $WaitSeconds)) {
        throw "Recipeasy $Tag did not answer on port $port within $WaitSeconds seconds"
    }
    $finished = $true
    Write-Host "Recipeasy $Tag is running on port $port."
} catch {
    $why = "$_"
} finally {
    # Not in the catch, which Ctrl+C skips.
    if (-not $finished) { Complete-FailedUpdate $why }
}
if (-not $finished) { exit 1 }
