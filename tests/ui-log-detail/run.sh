#!/usr/bin/env bash
# Linux with bwrap, /usr/bin/node and python3; requires installed deps and Chromium under /usr.
# run.sh WEB_NODE_MODULES PYTHON_SITE_PACKAGES PLAYWRIGHT_CORE (no installs or downloads).
set -euo pipefail
[[ $# == 3 ]] || { printf 'Usage: %s WEB_NODE_MODULES PYTHON_SITE_PACKAGES PLAYWRIGHT_CORE\n' "$0" >&2; exit 2; }
checks=$(cd -- "$(dirname -- "$0")" && pwd -P)
root=$(cd -- "$checks/../.." && pwd -P)
web_deps=$(realpath -e "$1"); py_deps=$(realpath -e "$2"); playwright=$(realpath -e "$3")
chrome=${CHROME_BIN:-/usr/bin/chromium}
[[ -x $chrome && -f $web_deps/vite/bin/vite.js && -f $playwright/index.js ]] || {
  printf 'Existing Chromium, Vite and Playwright Core are required. Nothing will be installed.\n' >&2; exit 2;
}
work=$(mktemp -d -- "${TMPDIR:?set TMPDIR to a scratch directory}/nimbus-log-detail.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT

# Copy working-tree bytes of tracked inputs only: no project config, .env, home,
# profiles or sessions. Vite and tsc may write caches inside node_modules.
git -C "$root" ls-files -z -- main.py CHANGELOG.md 'modules/*.py' web/src web/public \
    web/index.html web/package.json web/package-lock.json 'web/tsconfig*.json' web/vite.config.ts |
  tar -C "$root" --null -T - -cf - | tar -C "$work" -xf -
cp -a --reflink=auto -- "$web_deps" "$work/web/node_modules"

# No host /run, /tmp, home, resolver sockets, displays or proxy environment.
# The kernel network namespace applies to Chromium, native curl and all children.
lib_mounts=(--ro-bind /lib /lib)
[[ ! -d /lib64 ]] || lib_mounts+=(--ro-bind /lib64 /lib64)
env -i PATH=/usr/bin bwrap --unshare-all --die-with-parent --new-session \
  --ro-bind /usr /usr --symlink usr/bin /bin "${lib_mounts[@]}" \
  --ro-bind /etc/fonts /etc/fonts --dev /dev --proc /proc --tmpfs /tmp \
  --dir /home/qa --dir /scratch --dir /state --perms 0700 --dir /run/qa \
  --bind "$work" /app --dir /checks \
  --ro-bind "$checks/server.py" /checks/server.py --ro-bind "$checks/preference.mjs" /checks/preference.mjs \
  --ro-bind "$py_deps" /deps/python \
  --ro-bind "$playwright" /deps/playwright-core --chdir /app/web \
  --setenv PATH /usr/bin --setenv LANG C.UTF-8 --setenv HOME /home/qa --setenv TMPDIR /scratch \
  --setenv XDG_RUNTIME_DIR /run/qa --setenv NIMBUS_DATA_ROOT /state \
  --setenv NIMBUS_SERVER http://127.0.0.1:1 --setenv PYTHONPATH /deps/python \
  --setenv PYTHONDONTWRITEBYTECODE 1 --setenv CHROME_BIN "$chrome" \
  --setenv HOST_NETNS "$(readlink /proc/self/ns/net)" -- /bin/bash -eu -c '
    node node_modules/typescript/bin/tsc -b
    node node_modules/vite/bin/vite.js build --outDir ../ui --emptyOutDir
    cd /app; exec python3 -sB /checks/server.py /checks/preference.mjs
  '
