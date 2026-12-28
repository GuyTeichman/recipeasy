#!/usr/bin/env bash
# Update Recipeasy on a Linux host (the Pi) to a release, and restart its service. See docs/deploy.md.
#
#   scripts/update.sh            # the newest release
#   scripts/update.sh v0.2.0     # a given one
#
# Pulls only: it fetches the tag from GitHub and the release's built web app, so the host needs no inbound access
# and no Node. It backs up first (when RECIPEASY_BACKUP_DIR is set), because the new version may migrate the
# database on start-up and an older version cannot open a migrated one. The data dir itself is never touched.
#
# What a failure leaves (docs/deploy.md, "If an update goes wrong"): until the new version is first started, the
# database is as it was, so the previous version, code and web app together, is put back and started. From then on the
# new version may have migrated the database, so the previous one is never started: the new one is left on, and the
# last lines say how to go back with the backup. scripts/update.ps1 is the same script for Windows.
#
# Environment: RECIPEASY_SERVICE (default recipeasy), the systemd unit to restart; RECIPEASY_RELEASES, where the
# release files are (default this project's GitHub releases); RECIPEASY_WAIT_SECONDS (default 60), how long the server
# may take to answer: its first start may migrate the database and rebuild the search rows.

answers() { # <seconds>
    local deadline=$((SECONDS + $1))
    while true; do
        # https -k only for the mkcert fallback, whose CA this shell may not trust; it is this machine either way.
        if curl -fsS --max-time 2 "http://127.0.0.1:$port/api/health" >/dev/null 2>&1 \
            || curl -fsSk --max-time 2 "https://127.0.0.1:$port/api/health" >/dev/null 2>&1; then
            return 0
        fi
        [ "$SECONDS" -lt "$deadline" ] || return 1
        sleep 1
    done
}

# Which release a commit is, or nothing if it is none.
release_tag() { git tag --points-at "$1" | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1 || true; }

# The files one version has and another has not.
dropped_files() { git diff --name-only --no-renames --diff-filter=D "$1" "$2"; }

# Removes files of the version that is going, which git may leave behind (a checkout that dies halfway): a migration among
# them would be run by the version that is coming. Only files by name, so none of the owner's own.
remove_files() { # <names, one a line>
    local file
    while IFS= read -r file; do
        if [ -n "$file" ]; then rm -f -- "$file" || return 1; fi
    done <<<"$1"
}

# Asks an installed version for its port, data dir and backup dir, one a line. It knows every way .env may be written and
# what it accepts there; it only reads the settings, never the data. What it refuses is given by name, on stderr: the
# library's own message quotes the values, and one may be a password or a key.
read_settings() {
    backend/.venv/bin/python - <<'PY'
import sys
try:
    from recipeasy.config import Settings
    s = Settings()
    data = s.data_dir.resolve() if s.data_dir.is_symlink() else s.data_dir
    print(s.port, data, s.backup_dir or '', sep='\n')
except Exception as e:
    wrong = []
    for one in e.errors(include_input=False, include_context=False) if hasattr(e, 'errors') else []:
        name = '_'.join(str(part) for part in one['loc']).upper()
        name = name if not name or name.startswith('RECIPEASY_') else 'RECIPEASY_' + name
        wrong.append(': '.join(part for part in (name, one['msg']) if part))
    print('Not accepted in .env:', *(wrong or [type(e).__name__]), sep='\n- ', file=sys.stderr)
    print('Correct them, then run the update again.', file=sys.stderr)
    sys.exit(1)
PY
}

# Puts the previous version's code and web app back, or fails. Its packages too, but only with a warning if that fails:
# they cannot harm the database, and the server is asked afterwards whether it answers.
# shellcheck disable=SC2329 # called by `finish`
restore_previous() {
    git checkout --quiet --force --detach "$previous" || return 1
    remove_files "$arriving" || return 1
    [ -z "$(git status --porcelain --untracked-files=no)" ] || return 1
    if [ -d web/dist.old ]; then
        rm -rf web/dist || return 1
        mv -T web/dist.old web/dist || return 1
    elif [ "$had_dist" = no ]; then
        rm -rf web/dist || return 1
    fi
    (cd backend && uv sync --locked --no-dev --quiet) || echo "update: uv sync of the previous version failed" >&2
}

# The way back, written before the new version first starts: one command to run instead of lines to paste, of which the
# next would run when one fails. It lies in the checkout, but git does not track it, so no checkout replaces it.
write_go_back() {
    local restores=''
    if grep -F "$migrations" <<<"$arriving" >/dev/null; then restores=yes; fi
    {
        echo '#!/usr/bin/env bash'
        echo "# Goes back from Recipeasy $tag to $from, with the backup ${snapshot##*/} made just before that update."
        echo "# Written by scripts/update.sh, which replaces it at the next update. Run it: bash go-back.sh"
        printf '%s=%q\n' old "$from" old_commit "$previous" new "$tag" new_commit "$(git rev-parse HEAD)" repo "$repo" \
            snapshot "$snapshot" data "$data_dir" port "$port" restores "$restores"
        printf 'export %s=%q\n' RECIPEASY_SERVICE "$service" RECIPEASY_RELEASES "$releases" \
            RECIPEASY_WAIT_SECONDS "$wait_seconds"
        cat <<'BODY'
# What a run of this file got done, kept beside it by the backup's name, so that a run again goes on exactly from there.
ledger="$repo/go-back.state"
in_ledger() { [ -f "$ledger" ] && grep -qxF -- "$1" "$ledger"; }

# A restore cut short between its two renames leaves no data folder, and the one it replaced beside it.
aside() {
    local found=("$data".before-restore-*)
    [ -e "${found[-1]}" ] && printf '%s' "${found[-1]}"
}

main() {
    set -euo pipefail
    state='Nothing was changed.' doing='git' finished=no restoring=no
    trap finish EXIT
    trap 'doing="interrupted ($doing)"; exit 130' HUP INT TERM
    # Before the cd: it may have been started by a path relative to where it was.
    self="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
    cd "$repo"
    local head installed=no restored='' answer status=0 expected=0 deadline used moved
    # A later update of the old version's may leave this file be: it names a backup that is no longer the one to use.
    if in_ledger "used=$snapshot"; then
        doing='this file has gone back once already. It is used up'
        return 1
    fi
    head=$(git rev-parse HEAD)
    if [ "$head" != "$new_commit" ] && [ "$head" != "$old_commit" ]; then
        doing="this file goes back from $new to $old, and neither is installed. It is out of date"
        return 1
    fi
    # Once restored, the backup is no longer needed, and the old version's own backups may have cleaned it up.
    if [ -n "$restores" ] && in_ledger "restored=$snapshot"; then restored=yes; fi
    if [ -n "$restores" ] && [ -z "$restored" ] && [ ! -f "$snapshot/MANIFEST.json" ]; then
        doing="the backup is not at $snapshot. Its drive may not be connected; or $old has run again since, and then cleaned it up"
        return 1
    fi
    # The update moves dist.new into place last.
    if [ "$head" = "$old_commit" ] && [ -z "$(git status --porcelain --untracked-files=no)" ] \
        && [ -f web/dist/index.html ] && [ ! -e web/dist.new ]; then installed=yes; fi
    echo "This goes back from Recipeasy $new to $old."
    if [ -n "$restored" ]; then
        echo "The backup ${snapshot##*/} was restored by a run before, so it is not restored again."
    elif [ -n "$restores" ]; then
        echo "The data in $data is replaced by the backup ${snapshot##*/} (the time is UTC)."
        echo "What was saved after it is not in it. The folder it replaces is kept beside it."
        if [ ! -e "$data" ]; then
            # Only a restore this file began says where the folder went: an older one moved aside may be another's.
            if in_ledger "restoring=$snapshot" && moved=$(aside); then
                echo "$data is not there: a restore before was cut short, and the folder it replaced is $moved."
            else
                echo "$data is not there: the backup is restored in its place."
            fi
        fi
    fi
    if [ -n "$restores" ] && [ -z "$restored" ] && [ "$installed" = yes ] && systemctl is-enabled --quiet "$RECIPEASY_SERVICE"; then
        echo "NOTE: $old is installed and its service is on, so this was done before. Going on would undo what was saved since."
    fi
    if [ "${1:-}" != --yes ]; then
        doing='you did not type yes'
        read -r -p 'Type yes to go on: ' answer
        [ "$answer" = yes ]
    fi

    if [ "$installed" = no ]; then
        state='What the server is left with is said above.'
        if [ "$head" = "$old_commit" ]; then
            # Cut short before: from the start again, by the newer script, since the older one may start the server.
            doing="git checkout of $new"
            git checkout --quiet --force --detach "$new_commit"
        fi
        doing="$old was not installed, so nothing was restored"
        scripts/update.sh "$old" || status=$?
        # 3: installed, and off until its data is back.
        if [ -n "$restores" ]; then expected=3; fi
        [ "$status" -eq "$expected" ]
    fi
    if [ -n "$restores" ]; then
        doing="stopping the $RECIPEASY_SERVICE service"
        sudo systemctl disable --quiet --now "$RECIPEASY_SERVICE"
        state="Recipeasy $old is installed but STOPPED, and its service is off. The data folder is as it was."
        if [ -z "$restored" ]; then
            doing="writing $ledger"
            printf 'restoring=%s\n' "$snapshot" >>"$ledger"
            doing='the restore' restoring=yes
            backend/.venv/bin/recipeasy-restore "$snapshot" --data-dir "$data" --replace
            restoring=no
            state="Recipeasy $old is installed but STOPPED, and its service is off. The backup is restored."
            doing="writing $ledger"
            printf 'restored=%s\n' "$snapshot" >>"$ledger"
        fi
    fi
    state="Recipeasy $old is installed with its data, but its service could not be started."
    doing="starting the $RECIPEASY_SERVICE service"
    sudo systemctl enable --quiet "$RECIPEASY_SERVICE"
    sudo systemctl start "$RECIPEASY_SERVICE"
    state="Recipeasy $old is installed with its data and its service is on. See: journalctl -u $RECIPEASY_SERVICE -n 50"
    doing="no answer on port $port within $RECIPEASY_WAIT_SECONDS seconds"
    deadline=$((SECONDS + RECIPEASY_WAIT_SECONDS))
    until curl -fsS --max-time 2 "http://127.0.0.1:$port/api/health" >/dev/null 2>&1 \
        || curl -fsSk --max-time 2 "https://127.0.0.1:$port/api/health" >/dev/null 2>&1; do
        [ "$SECONDS" -lt "$deadline" ]
        sleep 1
    done
    finished=yes
    echo "Recipeasy $old is running again on port $port."
    # Retired: a later update by the old version's script, which may not replace it, must not leave it to be run again.
    local marked=yes
    printf 'used=%s\n' "$snapshot" 2>/dev/null >>"$ledger" || { marked=no; echo "WARNING: $ledger could not be written."; }
    used="$repo/go-back.used-$(date -u +%Y%m%dT%H%M%SZ).sh"
    if mv -- "$self" "$used"; then
        echo "This file has done its work: it is now ${used##*/}."
        if [ "$marked" = no ]; then echo 'It is not marked as used, so delete it: it must not be run again.'; fi
    elif [ "$marked" = yes ]; then
        echo "WARNING: $self could not be renamed; it is marked as used, so it will not run again."
    else
        echo "WARNING: $self could not be renamed nor marked as used: delete it, it must not be run again."
    fi
}

finish() {
    local moved
    [ "$finished" = no ] || return 0
    if [ "$restoring" = yes ] && [ ! -e "$data" ]; then
        moved=$(aside) || true
        state="Recipeasy $old is installed but STOPPED, and its service is off. The restore was cut short: $data is not there, and the folder it replaced is $moved."
    fi
    printf '\n%s\n' "go-back: STOPPED: $doing." "$state" \
        'Once the cause is put right, run the same command again: it goes on from where this is.' >&2
    exit 1
}

main "$@"; exit $?
BODY
    } >"$go_back"
}

# Runs whenever the script ends, also by Ctrl+C or a dropped connection. After a failure it leaves the server in the
# best state that is safe, and says which that is.
# shellcheck disable=SC2329 # called by the trap in `main`
finish() {
    local status=$? version
    [ "$finished" = no ] || return 0
    set +e
    trap '' HUP INT TERM PIPE
    [ "$status" -ne 0 ] || status=1
    exec >&2
    echo
    echo "update: FAILED: $doing"
    if [ "$stage" = started ]; then
        if [ "$start_asked" = no ]; then
            sudo systemctl enable --quiet "$service"
            if sudo systemctl start "$service"; then start_asked=yes; fi
        fi
        if [ "$start_asked" = yes ]; then
            echo "Recipeasy $tag is installed and its service is on, but it is not known to work. It may still be bringing the"
            echo "database up to date: try http://127.0.0.1:$port again in a minute."
        else
            echo "Recipeasy $tag is installed but STOPPED: its service could not be started. To start it:"
            echo "  $service_on"
        fi
        echo "What went wrong: journalctl -u $service -n 50"
        echo "The previous version was not started: it cannot open a database the new one may have changed."
        if [ -z "$snapshot" ]; then
            echo "There is no backup from before this update (RECIPEASY_BACKUP_DIR is not set), so do not go back to an older"
            echo "version: see \"If an update goes wrong\" in docs/deploy.md."
            exit "$status"
        fi
        echo "The backup made before this update: $snapshot"
        if [ "$go_back_written" = no ]; then
            echo "To go back to an earlier version, see \"If an update goes wrong\" in docs/deploy.md."
            exit "$status"
        fi
        echo "If it does not come up, go back to $from with that backup (it asks before it starts):"
        printf '  bash %q\n' "$go_back"
        exit "$status"
    fi
    if [ "$stage" = installing ]; then
        echo "Going back to ${from:-$previous}."
        if [ "$go_back_written" = yes ]; then rm -f "$go_back"; fi
        if ! restore_previous; then
            echo "Recipeasy is STOPPED and its service is off: the previous version could not be put back, and starting a mix of"
            echo "two versions could harm the database. The database was not changed, so no backup needs restoring."
            if [ -n "$snapshot" ]; then echo "The backup made before this update: $snapshot"; fi
            echo "Once the cause (above) is fixed:"
            printf '  cd %q\n' "$repo"
            echo "  git checkout --force --detach $previous"
            grep -F "$migrations" <<<"$arriving" | while IFS= read -r file; do
                if [ -e "$file" ]; then printf '  rm -f %q\n' "$file"; fi
            done
            if [ -d web/dist.old ]; then echo "  rm -rf web/dist && mv web/dist.old web/dist"; fi
            echo "  (cd backend && uv sync --locked --no-dev)"
            echo "  $service_on"
            exit "$status"
        fi
    fi
    rm -rf web/dist.new
    version=${from:+Recipeasy $from}
    version=${version:-the version from before the update}
    if [ "$stage" = untouched ]; then
        echo "Nothing was changed: $version is still installed, and the update did not stop it."
    elif [ "$was_on" = no ]; then
        # Perhaps because its database is a newer version's (going back, below), so it is not for the script to start.
        echo "$version is installed, and its service is off, as it was before this update. To start it:"
        echo "  $service_on"
    else
        if [ "$was_enabled" = yes ]; then sudo systemctl enable --quiet "$service"; fi
        sudo systemctl start "$service"
        if answers "$wait_seconds"; then
            echo "$version is running, as before the update."
        else
            echo "$version is installed, but it does NOT answer on port $port. To start it:"
            echo "  $service_on"
            echo "If that does not help, run 'uv sync --locked --no-dev' in $repo/backend and start it again. The log:"
            echo "  journalctl -u $service -n 50"
        fi
    fi
    echo "This run did not change the database, so it leaves nothing to restore."
    if [ -n "$snapshot" ]; then echo "The backup made before this update: $snapshot"; fi
    exit "$status"
}

# All in functions, run on the last line: bash reads a script as it runs, and `git checkout` rewrites this file.
main() {
    set -euo pipefail
    # Not local: `finish` reads them after main is left.
    repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
    cd "$repo"
    service=${RECIPEASY_SERVICE:-recipeasy}
    wait_seconds=${RECIPEASY_WAIT_SECONDS:-60}
    service_on="sudo systemctl enable --now $service"
    package=backend/src/recipeasy
    migrations="$package/db/migrations/"
    go_back="$repo/go-back.sh" go_back_written=no
    snapshot='' from='' start_asked=no finished=no
    # Until a version has answered: the app's default port, and no folders.
    port=8000 data_dir='' backup_dir=''
    # How far the update got, which is what decides what a failure may do:
    #   untouched   nothing was changed
    #   stopping    the service may be stopped, the installed version is whole
    #   installing  the code, packages or web app may be the new version's; the database is not
    #   started     the new version may have run, and migrated the database
    stage=untouched
    # What a failure is reported as: the step the script is at.
    doing='could not start'
    trap finish EXIT
    trap 'doing="interrupted ($doing)"; exit 130' HUP INT TERM

    # git must fail, not wait for a password.
    export GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=false GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -oBatchMode=yes}"

    local archive settings file
    releases=${RECIPEASY_RELEASES:-https://github.com/GuyTeichman/recipeasy/releases/download}
    previous=$(git rev-parse HEAD)
    from=$(release_tag "$previous")
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        doing='the checkout has local changes; commit or discard them first'
        return 1
    fi
    doing='git fetch'
    git fetch --tags --quiet origin
    doing='finding the newest release'
    # Releases only: a pre-release tag (v1.0.0-rc1) is never picked as the newest.
    tag=${1:-$(git tag --list 'v*.*.*' --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1)}
    if ! [[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || ! git rev-parse -q --verify "refs/tags/$tag^{commit}" >/dev/null; then
        doing="no release tag '$tag'"
        return 1
    fi
    echo "Updating to $tag"
    # Found out now, not once the server is stopped.
    doing='uv is not on the PATH'
    command -v uv >/dev/null
    was_on=yes was_enabled=yes
    systemctl is-enabled --quiet "$service" || was_enabled=no
    [ "$was_enabled" = yes ] || systemctl is-active --quiet "$service" || was_on=no
    doing='comparing the versions'
    leaving=$(dropped_files "$previous" "$tag")
    arriving=$(dropped_files "$tag" "$previous")
    while IFS= read -r file; do
        if [ -n "$file" ] && [ -e "$file" ]; then
            doing="$tag brings a file that is there already and not part of the installed version. Move it away: $file"
            return 1
        fi
    done <<<"$arriving"
    # A version without all the installed one's migrations cannot open its database.
    going_back=no older=no mute=no
    if grep -F "$migrations" <<<"$leaving" >/dev/null; then going_back=yes; fi
    if git merge-base --is-ancestor "$tag" "$previous" && [ "$(git rev-parse "$tag^{commit}")" != "$previous" ]; then
        older=yes
    fi
    doing='the installed version does not accept the settings in .env (above)'
    if settings=$(read_settings); then
        { read -r port; read -r data_dir; read -r backup_dir || true; } <<<"$settings"
    elif [ "$going_back$older" = nono ]; then
        return 1
    else
        # Going back is the way out of a version that does not work, so it cannot need that version's help.
        echo "WARNING: the installed version does not accept the settings in .env; going back to $tag without it, and" >&2
        echo "WARNING: without a new backup." >&2
        mute=yes
        # Only to see whether the server answers, should this fail; the older version is asked for its own once it is there.
        port=$(sed -n 's/^RECIPEASY_PORT=["'\'']\{0,1\}\([0-9][0-9]*\).*/\1/p' .env 2>/dev/null | tail -n 1)
        port=${port:-8000}
    fi

    # Left by an update that was killed: the previous web app, which is the only one if there is no current one.
    if [ -d web/dist.old ]; then
        if [ -d web/dist ]; then rm -rf web/dist.old; else mv -T web/dist.old web/dist; fi
    fi
    had_dist=no
    if [ -d web/dist ]; then had_dist=yes; fi

    # The built web app, checked against the release's checksum, unpacked beside the current one.
    archive="recipeasy-web-$tag.tar.gz"
    doing="downloading $archive"
    rm -rf web/dist.new
    mkdir -p web/dist.new
    curl -fsSL -o "web/dist.new/$archive" "$releases/$tag/$archive"
    curl -fsSL -o "web/dist.new/$archive.sha256" "$releases/$tag/$archive.sha256"
    doing="$archive does not match its checksum"
    (cd web/dist.new && sha256sum --check --quiet "$archive.sha256")
    doing="unpacking $archive"
    tar -xzf "web/dist.new/$archive" -C web/dist.new
    rm "web/dist.new/$archive" "web/dist.new/$archive.sha256"
    doing="$archive holds no index.html"
    test -f web/dist.new/index.html

    # Backed up while the server still runs, so the (possibly slow) off-site upload adds no downtime; a save made
    # in the seconds after it is not in this snapshot. Exit code 2: no backup folder is set. Anything else that
    # fails stops the update before it changes anything, unless it goes back to an older version, which changes nothing
    # in the database: a version that cannot start may not be able to back up either.
    doing='the backup'
    local status=0
    # One that refuses its settings cannot either, and would print their values.
    [ "$mute" = yes ] || backend/.venv/bin/recipeasy-backup || status=$?
    if [ "$mute" = yes ]; then
        : # said above
    elif [ "$status" -eq 0 ]; then
        snapshot="$backup_dir/$(head -n 1 "$backup_dir/latest.txt")"
    elif [ "$status" -eq 2 ]; then
        echo "WARNING: backups are off (RECIPEASY_BACKUP_DIR); updating without one." >&2
    elif [ "$going_back$older" != nono ]; then
        echo "WARNING: the backup failed; going back to $tag without a new one." >&2
    else
        doing='the backup failed; not updating'
        return 1
    fi

    # A restore puts its copy beside the data dir first (#562), and an older Pi setup left that folder root's. go-back.sh
    # restores only after an update that brought a migration, but a restore by hand needs the folder just the same. Said
    # now, while it is only a warning, not once a way back is needed.
    if [ -n "$snapshot" ] && [ -n "$data_dir" ]; then
        local holder
        holder=$(dirname -- "$data_dir")
        if [ -d "$holder" ] && [ ! -w "$holder" ]; then
            {
                echo "WARNING: $holder, which holds the data dir, is not yours to write to. A restore puts its copy there"
                echo "WARNING: first, so restoring the backup (by go-back.sh or by hand) would fail. Put it right before you need it:"
                printf 'WARNING:   sudo chown %q %q\n' "$(id -un)" "$holder"
                echo "WARNING: or move the data dir (\"The data dir of an older Pi setup\" in docs/deploy.md)."
            } >&2
        fi
    fi

    doing="stopping the $service service"
    stage=stopping
    # Off while updating, so a restart of the host halfway does not start a mix of two versions.
    sudo systemctl disable --quiet --now "$service"

    stage=installing
    doing="git checkout of $tag"
    git checkout --quiet --detach "$tag"
    # git can fail to replace a file and still exit with 0.
    [ -z "$(git status --porcelain --untracked-files=no)" ]
    remove_files "$leaving"
    doing="uv sync of $tag"
    (cd backend && uv sync --locked --no-dev --quiet)
    # Found out while the previous version can still come back, not by a server that does not start.
    doing="Recipeasy $tag does not accept the settings in $repo/.env (above)"
    settings=$(read_settings)
    doing='putting the web app in place'
    if [ "$had_dist" = yes ]; then mv -T web/dist web/dist.old; fi
    mv -T web/dist.new web/dist

    { read -r port; read -r data_dir; read -r backup_dir || true; } <<<"$settings"
    if [ "$going_back" = yes ]; then
        finished=yes
        rm -rf web/dist.old || true
        {
            echo
            echo "Recipeasy $tag is installed but STOPPED, and its service is off: it cannot open the newer version's database."
            echo "It needs the backup from before the update. go-back.sh restores it, if that is what you are running or the"
            echo "update that failed told you to; else see \"If an update goes wrong\" in docs/deploy.md."
        } >&2
        return 3
    fi

    if [ "$older" = no ]; then
        doing="writing $go_back"
        # One for an earlier update would now be out of date.
        rm -f "$go_back"
        if [ -n "$snapshot" ] && [ -n "$from" ] && [ "$from" != "$tag" ]; then
            go_back_written=yes
            write_go_back
        fi
    fi

    # Set before the service is started. From here the previous version stays off.
    stage=started
    rm -rf web/dist.old || true
    doing="starting the $service service"
    sudo systemctl enable --quiet "$service" || true
    sudo systemctl start "$service"
    start_asked=yes
    doing="Recipeasy $tag did not answer on port $port within $wait_seconds seconds"
    answers "$wait_seconds"
    finished=yes
    echo "Recipeasy $tag is running on port $port."
}

main "$@"; exit $?
