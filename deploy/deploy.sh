#!/bin/bash

# Cloud Cost Optimization Agent - Deployment Script
set -e

# Configuration
PROJECT_ID=${1:-"your-project-id"}
REGION=${2:-"us-central1"}
SERVICE_NAME="cloud-cost-agent"
IMAGE_NAME="gcr.io/${PROJECT_ID}/${SERVICE_NAME}"

echo "🚀 Deploying Cloud Cost Optimization Agent"
echo "Project: ${PROJECT_ID}"
echo "Region: ${REGION}"
echo "Service: ${SERVICE_NAME}"
echo

# Check if gcloud is installed and authenticated
if ! command -v gcloud &> /dev/null; then
    echo "❌ Error: gcloud CLI is not installed"
    echo "Please install: https://cloud.google.com/sdk/docs/install"
    exit 1
fi

# Set project
echo "📋 Setting project..."
gcloud config set project ${PROJECT_ID}

# Enable required APIs
echo "🔧 Enabling required APIs..."
gcloud services enable \
    cloudbuild.googleapis.com \
    run.googleapis.com \
    aiplatform.googleapis.com \
    monitoring.googleapis.com \
    logging.googleapis.com

# Create service account if it doesn't exist
echo "👤 Creating service account..."
SERVICE_ACCOUNT="${SERVICE_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

if ! gcloud iam service-accounts describe ${SERVICE_ACCOUNT} &> /dev/null; then
    gcloud iam service-accounts create ${SERVICE_NAME} \
        --display-name="Cloud Cost Optimization Agent"
    
    # Grant necessary permissions
    echo "🔐 Granting permissions..."
    gcloud projects add-iam-policy-binding ${PROJECT_ID} \
        --member="serviceAccount:${SERVICE_ACCOUNT}" \
        --role="roles/compute.viewer"
    
    gcloud projects add-iam-policy-binding ${PROJECT_ID} \
        --member="serviceAccount:${SERVICE_ACCOUNT}" \
        --role="roles/monitoring.viewer"
    
    gcloud projects add-iam-policy-binding ${PROJECT_ID} \
        --member="serviceAccount:${SERVICE_ACCOUNT}" \
        --role="roles/aiplatform.user"
    
    gcloud projects add-iam-policy-binding ${PROJECT_ID} \
        --member="serviceAccount:${SERVICE_ACCOUNT}" \
        --role="roles/storage.objectViewer"
        
    # Add custom role for cost optimization actions (if not in simulation mode)
    # gcloud projects add-iam-policy-binding ${PROJECT_ID} \
    #     --member="serviceAccount:${SERVICE_ACCOUNT}" \
    #     --role="roles/compute.instanceAdmin"
else
    echo "✅ Service account already exists"
fi

# Build and push image
echo "🏗️  Building Docker image..."
cd "$(dirname "$0")/.."  # Go to project root

gcloud builds submit --tag ${IMAGE_NAME} .

# Deploy to Cloud Run
echo "🚢 Deploying to Cloud Run..."

# Replace PROJECT_ID in cloud-run.yaml
sed "s/PROJECT_ID/${PROJECT_ID}/g" deploy/cloud-run.yaml > deploy/cloud-run-resolved.yaml

gcloud run services replace deploy/cloud-run-resolved.yaml \
    --region=${REGION}

# Clean up temporary file
rm deploy/cloud-run-resolved.yaml

# Get service URL
SERVICE_URL=$(gcloud run services describe ${SERVICE_NAME} \
    --region=${REGION} \
    --format="value(status.url)")

echo
echo "✅ Deployment completed successfully!"
echo "📊 Service URL: ${SERVICE_URL}"
echo "🔍 Logs: gcloud logs tail projects/${PROJECT_ID}/logs/run.googleapis.com%2Fstdout --format=json"
echo
echo "🎯 Next steps:"
echo "1. Set up AWS credentials in the Cloud Run environment"
echo "2. Configure monitoring and alerting"
echo "3. Set up approval workflows (Slack/Teams integration)"
echo "4. Review and adjust simulation mode settings"
echo

# Optionally test the deployment
read -p "Would you like to test the deployment? (y/n): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo "🧪 Testing deployment..."
    gcloud run services proxy ${SERVICE_NAME} --region=${REGION} &
    PROXY_PID=$!
    
    sleep 5
    
    # Test health endpoint (if implemented)
    echo "Testing health check..."
    curl -f http://localhost:8080/health || echo "Health check not available"
    
    # Clean up proxy
    kill $PROXY_PID 2>/dev/null || true
fi

echo "🎉 Cloud Cost Optimization Agent is ready!"