#!/usr/bin/env bash
# No real remotes, signing, builds or deployment hosts in this test.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
export HOME="$work" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_ALLOW_PROTOCOL=file
export GIT_AUTHOR_NAME=Tester GIT_AUTHOR_EMAIL=test@example.invalid
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
mkdir "$work/bin"
export PATH="$work/bin:$PATH" LOG="$work/ssh.log"
cat >"$work/bin/ssh" <<'SSH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$LOG"
cat >/dev/null
SSH
chmod +x "$work/bin/ssh"
git init -q --bare -b main "$work/upstream"
git init -q -b main "$work/source"
cd "$work/source"
git remote add origin "$work/upstream"
mkdir deploy
cp "$root/deploy.sh" .
cp "$root/deploy/check-main.sh" deploy/
cp "$root"/deploy/{shuying.sh,reading-stage.sh,shuying-receive.sh} deploy/
export FAIRING_DEPLOY_HOST=test
git add .
git commit -qm initial
git push -q origin main
base=$(git rev-parse HEAD)

reject() {
  : > "$LOG"
  if bash "$@" </dev/null >"$work/diagnostic" 2>&1 || [[ -s $LOG ]]; then
    echo "Expected rejection before SSH: $*" >&2
    exit 1
  fi
}

# Even a different branch or detached HEAD at the exact same commit is refused.
git switch -qc topic
reject deploy.sh reading-stage "$base"
grep -q 'clean main checkout' "$work/diagnostic"
reject deploy.sh reading-activate "$base" "$base"
grep -q 'clean main checkout' "$work/diagnostic"
reject deploy/reading-stage.sh
grep -q 'clean main checkout' "$work/diagnostic"
reject deploy.sh legacy-recovery
grep -q 'clean main checkout' "$work/diagnostic"
git switch -q --detach
reject deploy.sh reading-activate "$base" "$base"
git switch -q main
git config status.showUntrackedFiles no
touch untracked
reject deploy.sh reading-activate "$base" "$base"
rm untracked
echo '# edited' >> deploy.sh
reject deploy.sh reading-activate "$base" "$base"
git add deploy.sh
reject deploy.sh reading-activate "$base" "$base"
git commit -qm update
reject deploy.sh reading-activate "$base" "$base"
grep -q 'current origin/main' "$work/diagnostic"
git push -q origin main
head=$(git rev-parse HEAD)
bash deploy.sh reading-stage "$base" </dev/null
grep -Fq "/$head && python3 -IB deploy/shuying.py stage $base" "$LOG"
bash deploy.sh reading-activate "$base" "$base" </dev/null
grep -Fq "/$head && python3 -IB deploy/shuying.py activate $base" "$LOG"
reject deploy.sh reading-activate "$base" "$base" "$base"
reject deploy.sh reading-stage "$base" "$base"
reject deploy.sh reading-activate "$base" main
reject deploy.sh reading-verify "$base" "$base" main

# Another checkout publishes without refreshing this checkout's remote-tracking ref.
git switch -qc other
git commit --allow-empty -qm later
git push -q "$work/upstream" HEAD:main
git switch -q main
[[ $(git rev-parse origin/main) == "$head" ]] || exit 1
reject deploy.sh reading-activate "$base" "$base"
grep -q 'current origin/main' "$work/diagnostic"
git remote set-url origin "$work/missing"
reject deploy.sh reading-activate "$base" "$base"
grep -q 'Cannot verify origin/main' "$work/diagnostic"
bash deploy.sh reading-verify "$base" "$head" "$base" </dev/null
grep -Fq "/$base && python3 -IB deploy/shuying.py verify $base $head" "$LOG"
echo "Main-only release checks passed"
