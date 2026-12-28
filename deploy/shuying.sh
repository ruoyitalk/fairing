#!/usr/bin/env bash
# Build from the running reading image. All non-web assets and the live DB stay on the host.
set -euo pipefail
cd "$(dirname "$0")/.."
action=${1:?stage, activate or verify}
previous=${2:?current reader commit}
movie=${3:-}
host=${FAIRING_DEPLOY_HOST:-homeserver-cf}
[[ $action =~ ^(stage|activate|verify)$ && $previous =~ ^[0-9a-f]{40}$ ]] || exit 2
[[ $host =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 2
if [[ $action == stage ]]; then
    [[ $# == 2 ]] || { echo 'Stage expects the previous release only.' >&2; exit 2; }
else
    [[ $movie =~ ^[0-9a-f]{40}$ ]] || exit 2
fi
sha=$(git rev-parse --verify HEAD)
if [[ $action == verify ]]; then
    changes=$(git status --porcelain=v1 --untracked-files=normal)
    [[ -z "$changes" && $# -le 4 ]] || exit 2
    if [[ $# == 4 ]]; then
        [[ $4 =~ ^[0-9a-f]{40}$ ]] || exit 2
        git merge-base --is-ancestor "$4" "$sha"
        sha=$4
    fi
else
    [[ $# -le 3 ]] || { echo 'Release commands take no revision override.' >&2; exit 2; }
    bash deploy/check-main.sh "$sha"
fi
git merge-base --is-ancestor "$previous" "$sha"
sshcmd=(ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=25 -o ServerAliveInterval=8 -o ServerAliveCountMax=5 "$host")
dest=/opt/docker/fairing-releases/$sha
if [[ $action = stage ]]; then
    # A reconnect may reuse exactly the same release. A partial archive never becomes a release.
    digest=$(git archive --format=tar "$sha" | shasum -a 256 | awk '{print $1}')
    receive=$(python3 -B -c 'import shlex; print(shlex.quote(open("deploy/shuying-receive.sh").read()))')
    git archive --format=tar "$sha" | "${sshcmd[@]}" "bash -c $receive deploy $sha $digest"
    # Only this build step receives dependency bytes. Both ends verify the pin.
    python3 -IB deploy/pdf-wheel.py | "${sshcmd[@]}" "cd $dest && python3 -IB deploy/shuying.py stage $previous"
else
    "${sshcmd[@]}" "cd $dest && python3 -IB deploy/shuying.py $action $previous $movie"
fi
