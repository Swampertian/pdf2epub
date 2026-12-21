#!/usr/bin/env bash
# Set up and start the pdf2epub desktop UI (the Thorium fork in ui/) on top of
# this checkout's Python backend.
#
#   scripts/run.sh [--rebuild] [-- <electron args>]   set up what is missing, then start the UI
#   scripts/run.sh --setup [--rebuild]                set up only (backend venv, UI deps and build)
#
# Requirements: uv, Node >= 22, npm >= 12. An NVIDIA GPU is optional.
#
# Each run:
#   1. syncs .venv with `uv sync --locked`; the torch build follows PDF2EPUB_TORCH
#      (cu132 or cpu; default: cu132 if nvidia-smi works, else cpu), as in worktree.sh
#   2. runs `npm ci` in ui/ when package-lock.json changed, and fetches the Electron binary
#   3. builds the UI when ui/src or its build config is newer than the last build
#      (--rebuild forces it)
#   4. starts Electron with PDF2EPUB_ROOT set to this checkout, so PDF imports go through
#      `uv run pdf2epub-worker`
#
# The UI library lives in PDF2EPUB_UI_DATA (default: $XDG_DATA_HOME/pdf2epub/ui), never in
# an installed Thorium's profile. Surya models download on the first text conversion
# (about 3.3 GB, see README).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ui="$root/ui"

usage() {
    sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'
    exit "${1:-1}"
}

setup_only=false
rebuild=false
electron_args=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --setup) setup_only=true ;;
        --rebuild) rebuild=true ;;
        -h|--help) usage 0 ;;
        --) shift; electron_args=("$@"); break ;;
        *) echo "Unknown option: $1" >&2; usage ;;
    esac
    shift
done

# --- requirements ------------------------------------------------------------
missing=()
command -v uv >/dev/null || missing+=("uv (https://docs.astral.sh/uv/getting-started/installation/)")
if command -v node >/dev/null; then
    node_major="$(node -p 'process.versions.node.split(".")[0]')"
    (( node_major >= 22 )) || missing+=("Node >= 22 (found $(node -v))")
else
    missing+=("Node >= 22")
fi
if command -v npm >/dev/null; then
    npm_major="$(npm -v | cut -d. -f1)"
    (( npm_major >= 12 )) || missing+=("npm >= 12 (found $(npm -v); try: npm install -g npm@12)")
else
    missing+=("npm >= 12")
fi
if (( ${#missing[@]} )); then
    echo "Missing requirements:" >&2
    printf '  - %s\n' "${missing[@]}" >&2
    exit 1
fi

# --- backend -----------------------------------------------------------------
torch="${PDF2EPUB_TORCH:-$(nvidia-smi >/dev/null 2>&1 && echo cu132 || echo cpu)}"
echo "Backend: syncing .venv (torch: $torch)..."
(cd "$root" && uv sync --locked --extra "$torch")

# --- UI dependencies ---------------------------------------------------------
cd "$ui"
# npm writes node_modules/.package-lock.json on install; an older one means the lockfile changed.
if [[ ! -f node_modules/.package-lock.json || package-lock.json -nt node_modules/.package-lock.json ]]; then
    echo "UI: installing dependencies..."
    npm ci --ignore-scripts --allow-git=root
    rm -f dist/main.js   # dependencies changed, so rebuild
fi
if [[ ! -f node_modules/electron/path.txt ]]; then
    echo "UI: downloading the Electron binary..."
    node node_modules/electron/install.js
fi

# --- UI build ----------------------------------------------------------------
if $rebuild || [[ ! -f dist/main.js ]] \
    || [[ -n "$(find src package.json webpack*.js tsconfig*.json -newer dist/main.js -print -quit)" ]]; then
    echo "UI: building..."
    npm run build
fi

$setup_only && { echo "Setup done. Start the UI with: scripts/run.sh"; exit 0; }

# --- start -------------------------------------------------------------------
data="${PDF2EPUB_UI_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/pdf2epub/ui}"
mkdir -p "$data"
echo "Starting the UI (library: $data)..."
PDF2EPUB_ROOT="$root" exec ./node_modules/.bin/electron . --user-data-dir="$data" ${electron_args[@]+"${electron_args[@]}"}
