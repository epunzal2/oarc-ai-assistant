#!/usr/bin/env bash
# One tiny request per deployment: proves the endpoint, auth and request shape.
source "$(dirname "$0")/common.sh"
BASE="$(foundry_base_url)"
CRED="$(foundry_credential)"
if [[ "${FOUNDRY_AUTH_MODE:-api-key}" == "bearer" ]]; then AUTH_HEADER="Authorization: Bearer ${CRED}"; else AUTH_HEADER="api-key: ${CRED}"; fi

status=0
for model in $(model_names); do
  log "Smoke test: ${model}"
  body="$(printf '{"model":"%s","messages":[{"role":"user","content":"Reply with the single word OK."}],"max_completion_tokens":300,"reasoning_effort":"%s"}' \
    "$model" "${FOUNDRY_REASONING_EFFORT:-low}")"
  out="$(curl -sS -w '\n%{http_code}' "${BASE}/v1/chat/completions" \
    -H "Content-Type: application/json" -H "$AUTH_HEADER" -d "$body")"
  code="${out##*$'\n'}"; json="${out%$'\n'*}"
  if [[ "$code" == "200" ]]; then
    python3 -c 'import json,sys; d=json.load(sys.stdin); u=d.get("usage",{}); print("reply:", d["choices"][0]["message"].get("content")); print("tokens in/out:", u.get("prompt_tokens"), u.get("completion_tokens"))' <<<"$json"
  else
    echo "HTTP ${code}: ${json:0:400}"; status=1
  fi
done
exit $status
