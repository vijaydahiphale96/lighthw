#!/bin/bash
# PRD-01 AC-4: in each repo given, .env is git-ignored and untracked, and no line in the
# whole history matches an OpenRouter key or a filled-in OPENROUTER_API_KEY= line.
# Prints only where a hit is, never the hit itself. Runs in tool mode (make check-secrets).
set -u
# A filled-in line is OPENROUTER_API_KEY= followed by a value; a value starting with `[` is
# excluded so that a regex like this one (a bracket expression, never a key) isn't a hit.
KEY_RE='sk-or-v1-[0-9a-f]{32,}|OPENROUTER_API_KEY=[^[:space:][]'
rc=0
for r in "$@"; do
  if ! git -C "$r" check-ignore -q .env; then
    echo "FAIL $r: .env is not git-ignored"; rc=1
  fi
  if git -C "$r" ls-files --error-unmatch .env >/dev/null 2>&1; then
    echo "FAIL $r: .env is tracked"; rc=1
  fi
  n=$(git -C "$r" log -p --all | grep -cE "$KEY_RE")
  commits=$(git -C "$r" rev-list --all | wc -l | tr -d ' ')
  if [ "$n" != "0" ]; then
    echo "FAIL $r: $n history lines match a key pattern"; rc=1
  else
    echo "PASS $r: .env ignored and untracked; no key pattern in $commits commits"
  fi
done
exit $rc
