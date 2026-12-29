#!/bin/bash
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

USAGE="Usage: ./bin/release.sh [--dry-run] [--patch|--minor|--major|patch|minor|major]"
DRY_RUN=0
BUMP_TYPE=""
FILES=(pyproject.toml)
fail() { echo "❌ $1" >&2; exit 1; }

if [ $# -eq 1 ] && { [ "$1" = "-h" ] || [ "$1" = "--help" ]; }; then
  echo "$USAGE"
  exit 0
fi

for arg in "$@"; do
  case "$arg" in
    --dry-run)
      DRY_RUN=1
      ;;
    --patch | patch)
      [ -z "$BUMP_TYPE" ] || fail "$USAGE"
      BUMP_TYPE="patch"
      ;;
    --minor | minor)
      [ -z "$BUMP_TYPE" ] || fail "$USAGE"
      BUMP_TYPE="minor"
      ;;
    --major | major)
      [ -z "$BUMP_TYPE" ] || fail "$USAGE"
      BUMP_TYPE="major"
      ;;
    *)
      fail "$USAGE"
      ;;
  esac
done
BUMP_TYPE=${BUMP_TYPE:-patch}

VERSION=$(uv version --short --dry-run --bump "$BUMP_TYPE" | sed 's/.*=> //')

if [ "$DRY_RUN" = 1 ]; then
  echo "🔍 Dry run for v$VERSION..."
else
  echo "🚀 Releasing v$VERSION..."
  [ "$(git branch --show-current)" = main ] || fail "Switch to main first"
  [ -z "$(git status --porcelain)" ] || fail "Commit or remove your local changes first"
  gh auth status >/dev/null 2>&1 || fail "Log in to GitHub first: gh auth login"
  git fetch -q --tags origin main
  [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || fail "main differs from origin/main. Pull or push first"
fi
! git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null || fail "The tag v$VERSION already exists"

echo "🧪 Running the tests..."
uv run python tests/run.py

PREV_TAG=$(git describe --tags --abbrev=0 2>/dev/null || true)
NOTES=$(git log --no-merges --pretty=format:"- %s" ${PREV_TAG:+"$PREV_TAG..HEAD"})

if [ "$DRY_RUN" = 1 ]; then
  echo "🔨 Building and checking the package..."
  rm -rf dist
  if ! { uv build -q && uvx -q twine check --strict dist/*; }; then
    rm -rf dist
    fail "The package could not be built"
  fi
  rm -rf dist
  echo "✅ Dry run passed for v$VERSION (would bump ${FILES[*]}, commit, tag v$VERSION, push, upload to PyPI, and create GitHub release)"
  exit 0
fi

echo "🔨 Building the package..."
uv version -q --frozen "$VERSION"
rm -rf dist
if ! { uv build -q && uvx -q twine check --strict dist/*; }; then
  git checkout -q -- "${FILES[@]}"
  fail "The package could not be built. Nothing was released"
fi

echo "📌 Committing and tagging..."
git add "${FILES[@]}"
git commit -q -m "chore: release v$VERSION"
git tag "v$VERSION"

echo "⬆️  Pushing..."
if ! git push -q --atomic origin main "v$VERSION"; then
  git tag -d "v$VERSION" >/dev/null
  git reset -q --hard HEAD~1
  fail "The push failed. Nothing was released"
fi

echo "🐍 Publishing to PyPI..."
uvx -q twine upload dist/* ||
  fail "v$VERSION is pushed, but is not on PyPI or GitHub Releases. Run: uvx twine upload dist/* && gh release create v$VERSION --title v$VERSION --generate-notes"

echo "📦 Creating the GitHub release..."
gh release create "v$VERSION" --title "v$VERSION" --notes "$NOTES" ||
  fail "v$VERSION is on PyPI, but has no GitHub release. Run: gh release create v$VERSION --title v$VERSION --generate-notes"

echo "✅ Released v$VERSION"
