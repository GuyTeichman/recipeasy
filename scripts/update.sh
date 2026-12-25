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

# Puts the previous version's code and web app back, or fails. Its packages too, but only with a warning if that fails:
# they cannot harm the database, and the server is asked afterwards whether it answers.
# shellcheck disable=SC2329 # called by `finish`
restore_previous() {
    git checkout --quiet --force --detach "$previous" || return 1
    # A checkout that failed halfway leaves new files git does not track yet. A new migration among them would be run
    # by the previous version. Nothing ignored (.env, data, .venv) is removed.
    git clean -fdq -- "$package" || return 1
    [ -z "$(git status --porcelain -- "$package")" ] || return 1
    [ -z "$(git status --porcelain --untracked-files=no)" ] || return 1
    if [ -d web/dist.old ]; then
        rm -rf web/dist || return 1
        mv -T web/dist.old web/dist || return 1
    elif [ "$had_dist" = no ]; then
        rm -rf web/dist || return 1
    fi
    (cd backend && uv sync --locked --no-dev --quiet) || echo "update: uv sync of the previous version failed" >&2
}

print_restore() { # <snapshot>
    echo "  sudo systemctl disable --now $service"
    printf '  %q %q --data-dir %q --replace\n' "$repo/backend/.venv/bin/recipeasy-restore" "$1" "$data_dir"
    echo "  $service_on"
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
        if [ "$start_asked" = no ] && sudo systemctl start "$service"; then
            start_asked=yes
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
        if [ -z "$from" ] || [ "$from" = "$tag" ]; then
            echo "To go back to an earlier version, see \"If an update goes wrong\" in docs/deploy.md."
            exit "$status"
        fi
        echo "If it does not come up, go back to $from, in this order (what was saved after that backup is not in it; the"
        echo "data folder it replaces is kept beside it):"
        printf '  %s%q %s\n' "$([ "$service" = recipeasy ] || echo "RECIPEASY_SERVICE=$service ")" "$repo/scripts/update.sh" "$from"
        print_restore "$snapshot"
        exit "$status"
    fi
    if [ "$stage" = installing ]; then
        echo "Going back to ${from:-$previous}."
        if ! restore_previous; then
            sudo systemctl disable "$service"
            echo "Recipeasy is STOPPED and its service is off: the previous version could not be put back, and starting a mix of"
            echo "two versions could harm the database. The database was not changed, so no backup needs restoring."
            if [ -n "$snapshot" ]; then echo "The backup made before this update: $snapshot"; fi
            echo "Once the cause (above) is fixed:"
            printf '  cd %q\n' "$repo"
            echo "  git checkout --force --detach $previous && git clean -fdq -- $package"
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
    echo "The database was not changed, so no backup needs restoring."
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
    snapshot='' from='' start_asked=no finished=no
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

    local releases archive known migrations settings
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
    was_on=yes
    systemctl is-enabled --quiet "$service" || systemctl is-active --quiet "$service" || was_on=no
    # Asked of the installed version, which knows every way .env may be written.
    doing='reading the settings'
    settings=$(backend/.venv/bin/python -c 'from recipeasy.config import Settings; s = Settings()
print(s.port, s.data_dir, s.backup_dir or "", sep="\n")')
    { read -r port; read -r data_dir; read -r backup_dir || true; } <<<"$settings"
    # A version without all the installed one's migrations cannot open its database.
    doing='comparing the versions'
    migrations="$package/db/migrations/"
    known=$(git ls-tree --name-only "$tag" "$migrations")
    going_back=no
    migrations=$(git ls-tree --name-only "$previous" "$migrations")
    if grep -vxF -e "$known" <<<"$migrations" >/dev/null; then going_back=yes; fi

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
    # fails stops the update before it changes anything, unless it goes back to an older version: that one is not
    # started here, and a version that cannot start may not be able to back up either.
    doing='the backup'
    local status=0
    backend/.venv/bin/recipeasy-backup || status=$?
    if [ "$status" -eq 0 ]; then
        snapshot="$backup_dir/$(head -n 1 "$backup_dir/latest.txt")"
    elif [ "$status" -eq 2 ]; then
        echo "WARNING: backups are off (RECIPEASY_BACKUP_DIR); updating without one." >&2
    elif [ "$going_back" = yes ]; then
        echo "WARNING: the backup failed; going back to $tag without a new one." >&2
    else
        doing='the backup failed; not updating'
        return 1
    fi

    doing="stopping the $service service"
    stage=stopping
    sudo systemctl stop "$service"

    stage=installing
    doing="git checkout of $tag"
    git checkout --quiet --detach "$tag"
    # git can fail to replace a file and still exit with 0.
    [ -z "$(git status --porcelain --untracked-files=no)" ]
    doing="uv sync of $tag"
    (cd backend && uv sync --locked --no-dev --quiet)
    doing='putting the web app in place'
    if [ "$had_dist" = yes ]; then mv -T web/dist web/dist.old; fi
    mv -T web/dist.new web/dist

    if [ "$going_back" = yes ]; then
        doing='turning the service off'
        # Off, not only stopped, so a restart of the host does not start it either.
        sudo systemctl disable "$service"
        finished=yes
        rm -rf web/dist.old || true
        {
            echo
            echo "Recipeasy $tag is installed but STOPPED, and its service is off: it cannot open the newer version's database."
            echo "Restore the backup made before the update. The update that failed named it; or it is the newest one in"
            echo "${backup_dir:-your backup folder} whose MANIFEST.json has app_version ${tag#v}."
            print_restore "${backup_dir:-BACKUP_FOLDER}/THAT_BACKUP"
        } >&2
        return 1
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
