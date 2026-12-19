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
# Environment: RECIPEASY_SERVICE (default recipeasy), the systemd unit to restart; RECIPEASY_RELEASES, where the
# release files are (default this project's GitHub releases).

# All in a function, run on the last line: bash reads a script as it runs, and `git checkout` rewrites this file.
main() {
    set -euo pipefail
    local repo service releases tag archive port
    repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
    cd "$repo"
    service=${RECIPEASY_SERVICE:-recipeasy}
    releases=${RECIPEASY_RELEASES:-https://github.com/GuyTeichman/recipeasy/releases/download}

    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "update: the checkout has local changes; commit or discard them first" >&2
        return 1
    fi
    git fetch --tags --quiet origin
    # Releases only: a pre-release tag (v1.0.0-rc1) is never picked as the newest.
    tag=${1:-$(git tag --list 'v*.*.*' --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1)}
    if ! [[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || ! git rev-parse -q --verify "refs/tags/$tag^{commit}" >/dev/null; then
        echo "update: no release tag '$tag'" >&2
        return 1
    fi
    echo "Updating to $tag"

    # The built web app, checked against the release's checksum, unpacked beside the current one.
    archive="recipeasy-web-$tag.tar.gz"
    rm -rf web/dist.new && mkdir -p web/dist.new
    curl -fsSL -o "web/dist.new/$archive" "$releases/$tag/$archive"
    curl -fsSL -o "web/dist.new/$archive.sha256" "$releases/$tag/$archive.sha256"
    (cd web/dist.new && sha256sum --check --quiet "$archive.sha256")
    tar -xzf "web/dist.new/$archive" -C web/dist.new
    rm "web/dist.new/$archive" "web/dist.new/$archive.sha256"
    test -f web/dist.new/index.html

    # Backed up while the server still runs, so the (possibly slow) off-site upload adds no downtime; a save made
    # in the seconds after it is not in this snapshot. Exit code 2: no backup folder is set. Anything else that
    # fails stops the update before it changes anything.
    local status=0
    backend/.venv/bin/recipeasy-backup || status=$?
    if [ "$status" -eq 2 ]; then
        echo "update: backups are off (RECIPEASY_BACKUP_DIR); updating without one" >&2
    elif [ "$status" -ne 0 ]; then
        echo "update: the backup failed; not updating" >&2
        return 1
    fi

    local previous
    previous=$(git rev-parse HEAD)
    sudo systemctl stop "$service"
    # Only once the code and its environment are both in place is the web app swapped; if either fails, the
    # previous version is put back and started, so a failed update never leaves Recipeasy down or half-updated.
    if ! { git checkout --quiet --detach "$tag" && (cd backend && uv sync --locked --no-dev --quiet); }; then
        echo "update: could not install $tag; going back to $previous" >&2
        git checkout --quiet --force --detach "$previous"
        (cd backend && uv sync --locked --no-dev --quiet) || echo "update: uv sync of the previous version failed too; run it in backend/ before starting" >&2
        rm -rf web/dist.new
        sudo systemctl start "$service"
        return 1
    fi
    rm -rf web/dist.old
    if [ -d web/dist ]; then mv web/dist web/dist.old; fi
    mv web/dist.new web/dist
    rm -rf web/dist.old
    sudo systemctl start "$service"

    port=$(sed -n 's/^RECIPEASY_PORT=["'\'']\{0,1\}\([0-9]*\).*/\1/p' .env 2>/dev/null | tail -n 1)
    port=${port:-8000}
    for _ in $(seq 30); do
        # https -k only for the mkcert fallback, whose CA this shell may not trust; it is this machine either way.
        if curl -fsS "http://127.0.0.1:$port/api/health" >/dev/null 2>&1 \
            || curl -fsSk "https://127.0.0.1:$port/api/health" >/dev/null 2>&1; then
            echo "Recipeasy $tag is running on port $port."
            return 0
        fi
        sleep 1
    done
    echo "update: Recipeasy did not answer on port $port; see: journalctl -u $service -n 50" >&2
    return 1
}

main "$@"; exit $?
