#!/usr/bin/env bash
# Run from the VPS checkout with a reviewed full commit SHA. Never restart services.
set -euo pipefail
umask 077
rev=${1:?Provide reviewed full commit SHA}
title=${2:?Provide the exact study title}
mode=${3:-status}
[[ "$rev" =~ ^[0-9a-f]{40}$ && ( "$mode" == status || "$mode" == prepare ) ]] || exit 2
git merge-base --is-ancestor "$rev" origin/main
env_file="$PWD/.env.production"
test -r "$env_file"
export IMAGE_TAG="v12-plan-${rev:0:12}"
work=$(mktemp -d /opt/auvylen-v12-plan-XXXXXX)
git worktree add --detach "$work" "$rev" >&2
trap 'git worktree remove "$work"' EXIT
compose_plan() {
    docker compose --env-file "$env_file" -p auvylen-b -f "$work/docker-compose.prod.yml" --profile research "$@"
}
if ! docker image inspect "auvylen-api:$IMAGE_TAG" >/dev/null 2>&1; then
    compose_plan build api >&2
fi
run=(run --rm --no-deps -T --pull never -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1)
cli=(api python -m aevyra_api.studies.v12_preregister --title "$title")
compose_plan "${run[@]}" "${cli[@]}" </dev/null | {
    IFS= read -r report
    printf '%s\n' "$report"
    if [[ "$mode" == prepare ]]; then
        python3 -c 'import json,sys; sys.exit(json.loads(sys.argv[1])["status"]!="ready_to_prepare")' "$report"
    fi
}
[[ "$mode" == prepare ]] || exit 0
receipt=${4:?Provide the trusted local V1.2 seal receipt}
test -r "$receipt"
out=$(mktemp -d /root/auvylen-holdout-plan-XXXXXX)
chown 10001:10001 "$out"
printf 'Private output directory: %s\n' "$out" >&2
python3 - "$receipt" <<'PY' | compose_plan "${run[@]}" --volume "$out:/run/v12-plan:rw" "${cli[@]}" --prepare
import json, sys
with open(sys.argv[1]) as source:
    receipt = json.load(source)
if receipt.get("protocol") != "v12-candidate-sealed-v1" or receipt.get("candidate_persisted") is not True:
    sys.exit("Expected a sealed V1.2 receipt")
data = {key: receipt[key] for key in ("candidate_seal_sha256","candidate_sha256","review_sha256")}
with open("/dev/tty","r") as tty:
    for key in ("development_review_reference","subject_overlap_review_reference"):
        print(key + ": ", file=sys.stderr, end="", flush=True)
        data[key] = tty.readline().strip()
print(json.dumps(data))
PY
