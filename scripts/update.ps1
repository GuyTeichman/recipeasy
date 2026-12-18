# Update Recipeasy on Windows to a release, and restart its scheduled task. See docs/deploy.md.
#
#   powershell -ExecutionPolicy Bypass -File scripts\update.ps1            # the newest release
#   powershell -ExecutionPolicy Bypass -File scripts\update.ps1 v0.2.0     # a given one
#
# Run it from an elevated PowerShell (the task runs without a sign-in, and only an administrator can stop it).
# Pulls only: it fetches the tag from GitHub and the release's built web app, so the PC needs no inbound access and
# no Node. It backs up first (when RECIPEASY_BACKUP_DIR is set), because the new version may migrate the database
# on start-up and an older version cannot open a migrated one. The data dir itself is never touched.
param(
    [string]$Tag = '',
    [string]$TaskName = 'Recipeasy',
    [string]$Releases = 'https://github.com/GuyTeichman/recipeasy/releases/download'
)
$ErrorActionPreference = 'Stop'
# Native commands (git, uv) report failure by exit code, which PowerShell 5.1 does not turn into an error.
function Invoke-Checked {
    param([scriptblock]$Command, [string]$What)
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "update: $What failed (exit code $LASTEXITCODE)" }
}

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $repo

if (git status --porcelain --untracked-files=no) {
    throw 'update: the checkout has local changes; commit or discard them first'
}
Invoke-Checked { git fetch --tags --quiet origin } 'git fetch'
if (-not $Tag) {
    # Releases only: a pre-release tag (v1.0.0-rc1) is never picked as the newest.
    $Tag = git tag --list 'v*.*.*' --sort=-v:refname | Where-Object { $_ -match '^v\d+\.\d+\.\d+$' } | Select-Object -First 1
}
git rev-parse -q --verify "refs/tags/$Tag^{commit}" | Out-Null
if ($Tag -notmatch '^v\d+\.\d+\.\d+$' -or $LASTEXITCODE -ne 0) {
    throw "update: no release tag '$Tag'"
}
Write-Host "Updating to $Tag"
$port = 8000
$envFile = Join-Path $repo '.env'
if (Test-Path $envFile) {
    $line = Select-String -Path $envFile -Pattern '^RECIPEASY_PORT=["'']?(\d+)' | Select-Object -Last 1
    if ($line) { $port = [int]$line.Matches[0].Groups[1].Value }
}

# The built web app, checked against the release's checksum, unpacked beside the current one.
$archive = "recipeasy-web-$Tag.tar.gz"
$new = Join-Path $repo 'web\dist.new'
if (Test-Path $new) { Remove-Item -Recurse -Force $new }
New-Item -ItemType Directory -Force $new | Out-Null
$ProgressPreference = 'SilentlyContinue'
Invoke-WebRequest -UseBasicParsing -Uri "$Releases/$Tag/$archive" -OutFile (Join-Path $new $archive)
Invoke-WebRequest -UseBasicParsing -Uri "$Releases/$Tag/$archive.sha256" -OutFile (Join-Path $new "$archive.sha256")
$expected = ((Get-Content (Join-Path $new "$archive.sha256") -Raw).Trim() -split '\s+')[0]
$actual = (Get-FileHash -Algorithm SHA256 (Join-Path $new $archive)).Hash
if ($actual -ne $expected) { throw "update: $archive does not match its checksum" }
# Windows' own tar: a GNU tar from Git's tools, if first on PATH, reads C:\... as a remote host.
$tar = Join-Path $env:SystemRoot 'System32\tar.exe'
Invoke-Checked { & $tar -xzf (Join-Path $new $archive) -C $new } 'unpacking the web app'
Remove-Item (Join-Path $new $archive), (Join-Path $new "$archive.sha256")
if (-not (Test-Path (Join-Path $new 'index.html'))) { throw "update: $archive holds no index.html" }

# Backed up while the server still runs, so the (possibly slow) off-site upload adds no downtime; a save made in
# the seconds after it is not in this snapshot. Exit code 2: no backup folder is set. Anything else that fails
# stops the update before it changes anything.
& (Join-Path $repo 'backend\.venv\Scripts\recipeasy-backup.exe')
if ($LASTEXITCODE -eq 2) {
    Write-Warning 'Backups are off (RECIPEASY_BACKUP_DIR); updating without one.'
} elseif ($LASTEXITCODE -ne 0) {
    throw 'update: the backup failed; not updating'
}

# The server must be stopped before uv sync: Windows will not replace files a running Python has open.
$previous = (git rev-parse HEAD)
# Disabled while updating, so its every-5-minutes restart trigger (install-windows-task.ps1) cannot start the old
# server halfway through.
Disable-ScheduledTask -TaskName $TaskName | Out-Null
Stop-ScheduledTask -TaskName $TaskName
foreach ($i in 1..15) {
    if (-not (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Seconds 1
}
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    Enable-ScheduledTask -TaskName $TaskName | Out-Null
    Start-ScheduledTask -TaskName $TaskName
    throw "update: something still listens on port $port after stopping the $TaskName task; nothing was updated"
}
# Only once the code and its environment are both in place is the web app swapped; if either fails, the previous
# version is put back and started, so a failed update never leaves Recipeasy down or half-updated.
try {
    Invoke-Checked { git checkout --quiet --detach $Tag } 'git checkout'
    Push-Location backend
    try { Invoke-Checked { uv sync --locked --no-dev --quiet } 'uv sync' } finally { Pop-Location }
} catch {
    Write-Warning "Could not install ${Tag}: $_. Going back to $previous."
    git checkout --quiet --force --detach $previous
    Push-Location backend
    try { uv sync --locked --no-dev --quiet } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Write-Warning 'uv sync of the previous version failed too; run it in backend\ before starting.' }
    Remove-Item -Recurse -Force $new -ErrorAction SilentlyContinue
    Enable-ScheduledTask -TaskName $TaskName | Out-Null
    Start-ScheduledTask -TaskName $TaskName
    throw
}
$dist = Join-Path $repo 'web\dist'
$old = Join-Path $repo 'web\dist.old'
if (Test-Path $old) { Remove-Item -Recurse -Force $old }
if (Test-Path $dist) { Move-Item $dist $old }
Move-Item $new $dist
if (Test-Path $old) { Remove-Item -Recurse -Force $old }
Enable-ScheduledTask -TaskName $TaskName | Out-Null
Start-ScheduledTask -TaskName $TaskName

foreach ($i in 1..30) {
    try {
        try {
            Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/health" -TimeoutSec 2 | Out-Null
        } catch {
            # The mkcert fallback serves HTTPS only; mkcert -install made this machine trust its certificate.
            Invoke-RestMethod -Uri "https://localhost:$port/api/health" -TimeoutSec 2 | Out-Null
        }
        Write-Host "Recipeasy $Tag is running on port $port."
        return
    } catch {
        Start-Sleep -Seconds 1
    }
}
throw "update: Recipeasy did not answer on port $port; stop the task and run 'uv run --no-dev recipeasy' in backend\ to see why"
