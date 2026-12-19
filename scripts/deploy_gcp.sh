#!/usr/bin/env bash
# Deploy the daily job to Google Cloud Run Jobs, triggered by Cloud Scheduler.
#
#   PROJECT_ID=my-project bash scripts/deploy_gcp.sh
#
# Safe to re-run: each run rebuilds the image from the current commit and
# updates the job and schedule in place. The Gemini key is read from
# GEMINI_API_KEY (or .env) only when the secret does not exist yet, and is
# piped to Secret Manager without being printed.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?Set PROJECT_ID to your Google Cloud project id}"
REGION="${REGION:-us-central1}"          # Tier 1 region; the free tier is priced here
JOB="${JOB:-kbsync}"
SCHEDULE="${SCHEDULE:-0 3 * * *}"        # once a day, 03:00 UTC
KEY_SECRET_NAME="${KEY_SECRET_NAME:-gemini-api-key}"
REGISTRY_REPO="${REGISTRY_REPO:-kbsync}"
SA_NAME="${SA_NAME:-kbsync-job}"

SA="$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com"
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/$REGISTRY_REPO/$JOB:$(git rev-parse --short HEAD)"

step() { printf '\n==> %s\n' "$*"; }

# Under Git Bash on Windows both launchers break: the POSIX wrapper mangles
# paths and gcloud.cmd splits arguments containing spaces. Calling the SDK's
# Python entry point directly avoids both. Set CLOUDSDK_ROOT if it lives elsewhere.
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    CLOUDSDK_ROOT="${CLOUDSDK_ROOT:-$LOCALAPPDATA/Google/Cloud SDK/google-cloud-sdk}"
    CLOUDSDK_ROOT="${CLOUDSDK_ROOT//\\//}"
    gcloud() { "$CLOUDSDK_ROOT/platform/bundledpython/python.exe" "$CLOUDSDK_ROOT/lib/gcloud.py" "$@"; }
    ;;
esac

step "Using project $PROJECT_ID in $REGION"
gcloud config set project "$PROJECT_ID" >/dev/null

step "Enabling APIs"
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com \
  secretmanager.googleapis.com artifactregistry.googleapis.com

step "Service account $SA (runs the job and lets Scheduler start it)"
if ! gcloud iam service-accounts describe "$SA" >/dev/null 2>&1; then
  gcloud iam service-accounts create "$SA_NAME" --display-name "kbsync daily job"
fi

step "Secret $KEY_SECRET_NAME"
if ! gcloud secrets describe "$KEY_SECRET_NAME" >/dev/null 2>&1; then
  key="${GEMINI_API_KEY:-$(grep -E '^GEMINI_API_KEY=' .env 2>/dev/null | cut -d= -f2- || true)}"
  [ -n "$key" ] || { echo "GEMINI_API_KEY not set and not in .env" >&2; exit 1; }
  printf '%s' "$key" | gcloud secrets create "$KEY_SECRET_NAME" --replication-policy automatic --data-file=-
  unset key
fi
gcloud secrets add-iam-policy-binding "$KEY_SECRET_NAME" \
  --member "serviceAccount:$SA" --role roles/secretmanager.secretAccessor >/dev/null

step "Building and pushing $IMAGE"
if ! gcloud artifacts repositories describe "$REGISTRY_REPO" --location "$REGION" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$REGISTRY_REPO" --repository-format docker --location "$REGION"
fi
# Keep the 2 newest images so storage stays inside the free 0.5 GB.
gcloud artifacts repositories set-cleanup-policies "$REGISTRY_REPO" --location "$REGION" \
  --policy scripts/ar-cleanup-policy.json --no-dry-run >/dev/null
# A short-lived token avoids depending on the docker-credential-gcloud helper.
gcloud auth print-access-token | tr -d '\r' \
  | docker login -u oauth2accesstoken --password-stdin "https://$REGION-docker.pkg.dev" >/dev/null
docker build -t "$IMAGE" .
docker push "$IMAGE"

step "Cloud Run job $JOB"
gcloud run jobs deploy "$JOB" \
  --image "$IMAGE" \
  --region "$REGION" \
  --service-account "$SA" \
  --set-secrets "GEMINI_API_KEY=$KEY_SECRET_NAME:latest" \
  --tasks 1 --max-retries 1 --task-timeout 30m \
  --cpu 1 --memory 512Mi
gcloud run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
  --member "serviceAccount:$SA" --role roles/run.invoker >/dev/null

step "Cloud Scheduler job $JOB-daily ($SCHEDULE UTC)"
uri="https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/$JOB:run"
action=create
gcloud scheduler jobs describe "$JOB-daily" --location "$REGION" >/dev/null 2>&1 && action=update
gcloud scheduler jobs "$action" http "$JOB-daily" \
  --location "$REGION" --schedule "$SCHEDULE" --time-zone UTC \
  --uri "$uri" --http-method POST --oauth-service-account-email "$SA"

step "Done. Run it now with:"
echo "  gcloud run jobs execute $JOB --region $REGION --wait"
echo "Logs: https://console.cloud.google.com/run/jobs/details/$REGION/$JOB/logs?project=$PROJECT_ID"
