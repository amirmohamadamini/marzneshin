#!/bin/bash
# Usage: check_translations.sh [--warn-only] <locale.json>
#
# Lists translation keys used through t("...") in the dashboard that are
# missing from <locale.json>, and keys in <locale.json> that no literal
# t("...") call uses. Exits 1 when keys are missing, unless --warn-only is
# given. Extra keys never fail the check: many are used through
# dynamically built keys (e.g. t(`statuses.${status}`)) that grep can't see.

jq_pathify() {
  local key="$1"
  local jq_path=""
  IFS='.' read -ra parts <<< "$key"
  for part in "${parts[@]}"; do
    if [[ "$part" =~ ^[a-zA-Z0-9_]+$ ]]; then
      jq_path+=".${part}"
    else
      jq_path+="[\"$part\"]"
    fi
  done
  echo "$jq_path"
}

warn_only=0
if [[ "$1" == "--warn-only" ]]; then
  warn_only=1
  shift
fi

json_file=$1
if [[ -z "$json_file" || ! -f "$json_file" ]]; then
  echo "Usage: $0 [--warn-only] <locale.json>"
  exit 2
fi

# Emit GitHub annotations when running in Actions.
annotate() {
  local level="$1" msg="$2"
  if [[ -n "$GITHUB_ACTIONS" ]]; then
    echo "::${level} file=${json_file}::${msg}"
  else
    echo "${msg}"
  fi
}

tkeys_file=$(mktemp)
trap 'rm -f "$tkeys_file"' EXIT
grep --exclude-dir={node_modules,dist} -orPh "\Wt\([\"']\K[\w.-]+(?=[\"'])" ./dashboard | sort | uniq > "$tkeys_file"

missing_level=error
[[ $warn_only -eq 1 ]] && missing_level=warning

missingkc=0
while IFS= read -r key; do
  jq_query=$(jq_pathify "$key")
  if [[ "$jq_query" != .* ]]; then
    jq_query=".$jq_query"
  fi
  if ! jq -e "$jq_query // empty" "$json_file" > /dev/null; then
    annotate "$missing_level" "translation lacks $key"
    ((missingkc++))
  fi
done < "$tkeys_file"

extrakc=0
while IFS= read -r line; do
  [[ -z "$line" ]] && continue
  echo "found extra key $line"
  ((extrakc++))
done < <(jq -r 'paths(scalars) | join(".")' "$json_file" | grep -vxFf "$tkeys_file")

echo "missing keys: $missingkc, extra keys (not checked): $extrakc"
if [[ $missingkc -gt 0 && $warn_only -eq 0 ]]; then
  echo "Check failed: $json_file lacks $missingkc keys."
  exit 1
fi
echo "Check passed."
