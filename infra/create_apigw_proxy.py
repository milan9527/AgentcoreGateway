"""
Creates an API Gateway HTTP API that proxies all requests to the gaming API
running on this EC2 instance. This gives us an HTTPS endpoint that
AgentCore Gateway requires for OpenAPI targets.
"""

import boto3
import json
import sys

REGION = "us-east-1"
PRIVATE_IP = "172.31.43.221"
PORT = 8080
API_NAME = "NexusGamingProxy"

apigw = boto3.client("apigatewayv2", region_name=REGION)

# Check if API already exists
existing = apigw.get_apis()
for api in existing.get("Items", []):
    if api["Name"] == API_NAME:
        print(f"API already exists: {api['ApiEndpoint']}")
        print(json.dumps({"api_id": api["ApiId"], "endpoint": api["ApiEndpoint"]}))
        sys.exit(0)

# Create HTTP API with a catch-all proxy integration
print(f"Creating API Gateway HTTP API proxying to http://{PRIVATE_IP}:{PORT}...")

# Create the API
api = apigw.create_api(
    Name=API_NAME,
    ProtocolType="HTTP",
    Description="HTTPS proxy for Nexus Gaming API on EC2",
)
api_id = api["ApiId"]
endpoint = api["ApiEndpoint"]
print(f"  API created: {api_id}")
print(f"  Endpoint: {endpoint}")

# Create VPC Link for private integration (EC2 private IP)
# Actually, for a public EC2 with HTTP API, we can use a simple HTTP_PROXY integration
# pointing to the private IP (API Gateway can reach VPC IPs if in same VPC, or public IPs)

# Let's use the public IP instead since the security group might block private access from APIGW
# Actually API Gateway HTTP API can do HTTP_PROXY to any URL

# Create integration pointing to the EC2 private IP
integration = apigw.create_integration(
    ApiId=api_id,
    IntegrationType="HTTP_PROXY",
    IntegrationMethod="ANY",
    IntegrationUri=f"http://{PRIVATE_IP}:{PORT}/{{proxy}}",
    PayloadFormatVersion="1.0",
)
integration_id = integration["IntegrationId"]
print(f"  Integration created: {integration_id}")

# Create catch-all route
route = apigw.create_route(
    ApiId=api_id,
    RouteKey="ANY /{proxy+}",
    Target=f"integrations/{integration_id}",
)
print(f"  Route created: {route['RouteId']}")

# Also add root route
root_integration = apigw.create_integration(
    ApiId=api_id,
    IntegrationType="HTTP_PROXY",
    IntegrationMethod="ANY",
    IntegrationUri=f"http://{PRIVATE_IP}:{PORT}/",
    PayloadFormatVersion="1.0",
)
root_route = apigw.create_route(
    ApiId=api_id,
    RouteKey="ANY /",
    Target=f"integrations/{root_integration['IntegrationId']}",
)

# Create default stage with auto-deploy
stage = apigw.create_stage(
    ApiId=api_id,
    StageName="$default",
    AutoDeploy=True,
)
print(f"  Stage created with auto-deploy")

print(f"\n✅ API Gateway proxy ready!")
print(f"  HTTPS endpoint: {endpoint}")
print(f"  Proxying to: http://{PRIVATE_IP}:{PORT}")
print(json.dumps({"api_id": api_id, "endpoint": endpoint}))
