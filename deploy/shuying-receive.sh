#!/usr/bin/env bash
# Read a complete, verified Git archive before exposing its immutable release path.
set -euo pipefail
[[ $1 =~ ^[0-9a-f]{40}$ && $2 =~ ^[0-9a-f]{64}$ && $EUID -eq 0 ]]
dest=/opt/docker/fairing-releases/$1
umask 077
upload=$(mktemp -d "$dest.upload.XXXXXXXX")
trap 'rm -rf -- "$upload"' EXIT
cat > "$upload/source.tar"
printf '%s  %s\n' "$2" "$upload/source.tar" | sha256sum --check --status
mkdir "$upload/tree"
tar -xf "$upload/source.tar" --no-same-owner -C "$upload/tree"
chmod 0755 "$upload/tree"
if [[ -e "$dest" || -L "$dest" ]]; then
    [[ -d "$dest" && ! -L "$dest" ]]
    diff --no-dereference -qr "$upload/tree" "$dest" >/dev/null
else
    mv -T "$upload/tree" "$dest"
fi
