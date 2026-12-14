#!/usr/bin/env bash
set -Eeuo pipefail
rev=$1
export READING_SNAPSHOT="$3"
assets=$2
img=fairing:${rev:0:12}
test -f "$assets/assets/pdf.worker.min.mjs"
mkdir wheels
cp "$assets"/wheels/*.whl wheels/
cp -R "$assets"/assets .
cp -R "$assets"/market .
python3 - <<'VERIFY'
import json,hashlib,pathlib
wheels=json.loads(pathlib.Path('deploy/reading-lock.json').read_text())['wheels']
assert wheels=={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in pathlib.Path('wheels').glob('*.whl')}
VERIFY
docker build --network none --pull=false -f deploy/Dockerfile.reading --build-arg REVISION="$rev" -t "$img" . >build.log 2>&1 || { tail -20 build.log; exit 1; }
docker run --name "reading-tests-${rev:0:12}" --rm --network none --memory 3g --cpus 2 \
  "$img" python -m pytest -q --disable-warnings --tb=short >suite.log 2>&1 || { tail -23 suite.log; exit 1; }
tail -2 suite.log
python3 deploy/reading-runtime.py stage "$rev"
