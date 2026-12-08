#!/bin/sh
# Installs a pre-commit and pre-push hook that refuse key-shaped text and secrets files. Hooks are per clone, so run this once after cloning.
set -e
dir="$(git rev-parse --git-dir)/hooks"
cat > "$dir/secret-scan.sh" <<'HOOK'
#!/bin/sh
PATTERN='AIza[0-9A-Za-z_-]{35}'
bad=0
if git diff "$@" --name-only | grep -E '(^|/)secrets/|(^|/)\.env$' >/dev/null; then echo "BLOCKED: a secrets file is part of this change"; bad=1; fi
files=$(git diff "$@" -G"$PATTERN" --name-only)
if [ -n "$files" ]; then echo "BLOCKED: something shaped like a Google API key is in:"; echo "$files"; bad=1; fi
exit $bad
HOOK
printf '#!/bin/sh\nexec sh "$(git rev-parse --git-dir)/hooks/secret-scan.sh" --cached\n' > "$dir/pre-commit"
cat > "$dir/pre-push" <<'HOOK'
#!/bin/sh
zero=0000000000000000000000000000000000000000
while read local_ref local_sha remote_ref remote_sha; do
  [ "$local_sha" = "$zero" ] && continue
  if [ "$remote_sha" = "$zero" ]; then range="$local_sha"; else range="$remote_sha..$local_sha"; fi
  for c in $(git rev-list "$range" 2>/dev/null); do
    sh "$(git rev-parse --git-dir)/hooks/secret-scan.sh" "$c^!" || { echo "push refused: commit $c"; exit 1; }
  done
done
exit 0
HOOK
chmod +x "$dir/secret-scan.sh" "$dir/pre-commit" "$dir/pre-push"
echo "installed secret-scanning hooks in $dir"
