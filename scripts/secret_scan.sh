#!/bin/sh
# Fails if a secrets file is tracked, or any tracked file contains text shaped like a Google API key.
# Prints file names only, never the matching text. Used by CI and by the local git hooks (scripts/install_hooks.sh).
fail=0
bad=$(git ls-files | grep -E '(^|/)secrets/|(^|/)\.env$')
if [ -n "$bad" ]; then echo "BLOCKED: secrets files are tracked:"; echo "$bad"; fail=1; fi
hits=$(git grep -l -E 'AIza[0-9A-Za-z_-]{35}' -- . ':!tests/test_gcp_docs_server.py' 2>/dev/null)
if [ -n "$hits" ]; then echo "BLOCKED: text shaped like a Google API key in:"; echo "$hits"; fail=1; fi
[ "$fail" = 0 ] && echo "secret scan: clean"
exit $fail
