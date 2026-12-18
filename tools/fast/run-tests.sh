#!/usr/bin/env bash
# Offline tests for tools/fast (no network, no device). Exit non-zero on first failure.
set -e; here=$(cd "$(dirname "$0")" && pwd)
bash "$here/test/mp-ci.test.sh"; python3 "$here/test/stale.test.py"; python3 "$here/test/mre.test.py" >/dev/null; bash "$here/test/proof.test.sh"; bash "$here/test/pr-package.test.sh"
python3 -c "import ast,sys;[ast.parse(open(f).read()) for f in sys.argv[1:]]" "$here"/mre.py "$here"/apk.py && echo "syntax ok"
