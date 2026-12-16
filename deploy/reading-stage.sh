#!/usr/bin/env bash
# Stage a clean revision without stopping or replacing either current service.
set -euo pipefail
cd "$(dirname "$0")/.."
rev=$(git rev-parse --verify HEAD)
bash deploy/check-main.sh "$rev"
host=${FAIRING_DEPLOY_HOST:-homeserver-cf}
[[ $host =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 2
sshargs=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -o UpdateHostKeys=no)
snapshot=${READING_SNAPSHOT:?Set the verified on-server backup path}
[[ $snapshot =~ ^/var/backups/reading-[a-zA-Z0-9-]+$ ]] || exit 2
dest=/opt/docker/fairing-releases/$rev
assets=${READING_BUNDLE:-/opt/docker/fairing-releases/reading-assets-acquire-20261214}
[[ $assets =~ ^/opt/docker/fairing-releases/[A-Za-z0-9._-]+$ ]] || exit 2
git archive --format=tar "$rev" | ssh "${sshargs[@]}" "$host" "set -eu; mkdir -m 0755 '$dest'; tar -xf - -C '$dest'"
ssh "${sshargs[@]}" "$host" "cd '$dest' && bash deploy/reading-build.sh '$rev' '$assets' '$snapshot'"
