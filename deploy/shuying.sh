#!/usr/bin/env bash
# Build from the running reading image. All non-web assets and the live DB stay on the host.
set -euo pipefail
cd "$(dirname "$0")/.."
action=${1:?stage, activate or verify}
previous=${2:?current reader commit}
movie=${3:-}
host=${FAIRING_DEPLOY_HOST:-homeserver-cf}
[[ $action =~ ^(stage|activate|verify)$ && $previous =~ ^[0-9a-f]{40}$ ]]
[[ $host =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ && -z $(git status --porcelain) ]]
[[ ( $action = stage && -z $movie ) || $movie =~ ^[0-9a-f]{40}$ ]]
sha=$(git rev-parse HEAD)
git merge-base --is-ancestor "$previous" "$sha"
sshcmd=(ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=25 -o ServerAliveInterval=8 -o ServerAliveCountMax=5 "$host")
dest=/opt/docker/fairing-releases/$sha
if [[ $action = stage ]]; then
    # A reconnect may reuse exactly the same release. A partial archive never becomes a release.
    digest=$(git archive --format=tar "$sha" | shasum -a 256 | awk '{print $1}')
    receive=$(python3 -B -c 'import shlex; print(shlex.quote(open("deploy/shuying-receive.sh").read()))')
    git archive --format=tar "$sha" | "${sshcmd[@]}" "bash -c $receive deploy $sha $digest"
fi
"${sshcmd[@]}" "cd $dest && python3 -IB deploy/shuying.py $action $previous $movie"
