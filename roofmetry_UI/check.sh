#!/bin/sh
# Type check, unit tests and browser tests side by side. Arguments go to Playwright.
cd "$(dirname "$0")" || exit 1
out=$(mktemp -d)
(npx tsc --noEmit >"$out/types" 2>&1; echo $? >"$out/types.code") &
(npx vitest run >"$out/unit" 2>&1; echo $? >"$out/unit.code") &
(npx playwright test "$@" >"$out/browser" 2>&1; echo $? >"$out/browser.code") &
wait
failed=0
for part in types unit browser; do
  code=$(cat "$out/$part.code")
  echo "== $part: exit $code"
  tail -n 400 "$out/$part"
  [ "$code" = 0 ] || failed=1
done
rm -rf "$out"
exit $failed
