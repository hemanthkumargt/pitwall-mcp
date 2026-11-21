#!/usr/bin/env bash
# Deploy PitWall-MCP (API + HUD) to Cloud Run. Scales to zero; no database needed.
# Usage: PROJECT_ID=my-proj REGION=asia-south1 GROQ_API_KEY=... GEMINI_API_KEY=... ./deploy_gcp.sh
set -euo pipefail
: "${PROJECT_ID:?set PROJECT_ID}"
REGION="${REGION:-asia-south1}"
MOCK="${MOCK_LLM:-false}"
[ -z "${GROQ_API_KEY:-}${GEMINI_API_KEY:-}" ] && MOCK=true

gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

gcloud run deploy pitwall-backend --source . --region "$REGION" --allow-unauthenticated \
  --min-instances=0 --max-instances=2 --memory=2Gi --cpu=2 \
  --set-env-vars "MOCK_LLM=${MOCK},GROQ_API_KEY=${GROQ_API_KEY:-},GEMINI_API_KEY=${GEMINI_API_KEY:-},LLM_PROVIDER=groq"
API_URL="$(gcloud run services describe pitwall-backend --region "$REGION" --format='value(status.url)')"

# NEXT_PUBLIC_* is compile-time, so build the frontend image with the backend URL baked in.
cat > /tmp/pitwall-cloudbuild.yaml <<YAML
steps:
- name: gcr.io/cloud-builders/docker
  args: [build, --build-arg, NEXT_PUBLIC_API_URL=${API_URL}, -t, gcr.io/${PROJECT_ID}/pitwall-frontend, .]
images: [gcr.io/${PROJECT_ID}/pitwall-frontend]
YAML
gcloud builds submit frontend --config /tmp/pitwall-cloudbuild.yaml
gcloud run deploy pitwall-frontend --image "gcr.io/${PROJECT_ID}/pitwall-frontend" --region "$REGION" \
  --allow-unauthenticated --min-instances=0 --port 3000
echo "Backend:  $API_URL"
echo "HUD:      $(gcloud run services describe pitwall-frontend --region "$REGION" --format='value(status.url)')"
