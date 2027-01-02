#!/usr/bin/env bash
# Compile app/requirements*.txt from the .in files: every dependency, indirect ones too, with
# a hash per file. Run it after changing a pin by hand; Dependabot compiles its own PRs.
#
# Versions already in the .txt files stay as they are unless the .in file asks for another
# one. Runs in the image's Python version, so the result fits what the image installs.
# Arguments go to pip-compile, e.g. --upgrade-package urllib3.
set -euo pipefail

app="$(cd "$(dirname "$0")/../app" && pwd)"
python="$(sed -n 's/^FROM \(python:[^ ]*\) AS production$/\1/p' "$app/Dockerfile")"

docker run --rm -v "$app:/app:z" -w /app -e OWNER="$(id -u):$(id -g)" "$python" sh -euc '
    pip install --quiet --root-user-action=ignore --disable-pip-version-check pip-tools==7.7.0
    for name in requirements requirements-dev; do
        pip-compile --quiet --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url \
            --output-file="$name.txt" "$@" "$name.in"
        chown "$OWNER" "$name.txt"
    done
' compile "$@"

python3 "$(dirname "$0")/check_requirements_sync.py" && echo "app/requirements*.txt compiled."
