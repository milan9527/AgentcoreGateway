"""
Setup script: Creates AgentCore MCP Gateway for the Nexus Gaming Platform.

This script:
1. Creates a Cognito user pool with OAuth (inbound auth for the gateway)
2. Creates an AgentCore MCP Gateway with JWT authorization
3. Registers the gaming OpenAPI spec as a target with API key outbound auth
4. Creates an AgentCore Workload Identity for the AI agent
5. Saves all config to gateway_config.json

Usage:
    python setup_gateway.py [--region us-east-1] [--api-url http://localhost:8080]
"""

import argparse
import json
import logging
import time
import boto3
from pathlib import Path

from bedrock_agentcore_starter_toolkit.operations.gateway.client import GatewayClient


def setup_gateway(region: str, api_base_url: str):
    print("=" * 60)
    print("🎮 Nexus Gaming Platform — AgentCore Gateway Setup")
    print("=" * 60)
    print(f"Region:  {region}")
    print(f"API URL: {api_base_url}\n")

    client = GatewayClient(region_name=region)
    client.logger.setLevel(logging.INFO)

    # ── Step 1: Create OAuth authorizer (Cognito) ────────────────────────────
    print("Step 1: Creating Cognito OAuth authorizer (inbound auth)...")
    cognito_response = client.create_oauth_authorizer_with_cognito("NexusGaming")
    print("  ✓ Cognito user pool + app client created")
    print(f"  ✓ Discovery URL configured\n")

    # ── Step 2: Create MCP Gateway ───────────────────────────────────────────
    print("Step 2: Creating AgentCore MCP Gateway...")
    gateway = client.create_mcp_gateway(
        name="NexusGamingGateway",
        role_arn=None,  # auto-created
        authorizer_config=cognito_response["authorizer_config"],
        enable_semantic_search=True,
    )
    print(f"  ✓ Gateway created: {gateway['gatewayId']}")
    print(f"  ✓ Gateway URL: {gateway['gatewayUrl']}")

    # Fix IAM permissions for auto-created role
    client.fix_iam_permissions(gateway)
    print("  ⏳ Waiting 30s for IAM propagation...")
    time.sleep(30)
    print("  ✓ IAM permissions configured\n")

    # ── Step 3: Add Gaming API as OpenAPI target ─────────────────────────────
    print("Step 3: Adding Gaming API as OpenAPI target (outbound auth: API key)...")

    # Load the OpenAPI spec
    spec_path = Path(__file__).parent.parent / "gaming-api" / "openapi-spec.json"
    with open(spec_path) as f:
        openapi_spec = json.load(f)

    # Update the server URL to point to the actual gaming API
    openapi_spec["servers"] = [{"url": api_base_url}]

    gaming_target = client.create_mcp_gateway_target(
        gateway=gateway,
        name="NexusGamingAPI",
        target_type="openApiSchema",
        target_payload={"inlinePayload": json.dumps(openapi_spec)},
        credentials={
            "api_key": "nexus-gaming-api-key-2024",
            "credential_location": "HEADER",
            "credential_parameter_name": "X-API-Key",
        },
    )
    print(f"  ✓ Gaming API target added: {gaming_target['targetId']}\n")

    # ── Step 4: Create Workload Identity for the agent ───────────────────────
    print("Step 4: Creating AgentCore Workload Identity for AI agent...")
    agentcore_client = boto3.client("bedrock-agentcore", region_name=region)
    try:
        identity_response = agentcore_client.create_workload_identity(
            name="NexusGamingAgent",
        )
        workload_identity_id = identity_response["workloadIdentityId"]
        print(f"  ✓ Workload Identity created: {workload_identity_id}\n")
    except Exception as e:
        print(f"  ⚠ Workload Identity creation skipped: {e}")
        workload_identity_id = None

    # ── Step 5: Save configuration ───────────────────────────────────────────
    config = {
        "gateway_url": gateway["gatewayUrl"],
        "gateway_id": gateway["gatewayId"],
        "region": region,
        "api_base_url": api_base_url,
        "client_info": cognito_response["client_info"],
        "workload_identity_id": workload_identity_id,
        "target_id": gaming_target["targetId"],
    }

    config_path = Path(__file__).parent / "gateway_config.json"
    with open(config_path, "w") as f:
        json.dump(config, f, indent=2)

    print("=" * 60)
    print("✅ Setup complete!")
    print(f"  Gateway URL:  {gateway['gatewayUrl']}")
    print(f"  Gateway ID:   {gateway['gatewayId']}")
    print(f"  Config saved: {config_path}")
    print()
    print("Next steps:")
    print("  1. Start the gaming API:    cd gaming-api && uvicorn main:app --port 8080")
    print("  2. Start the agent backend: cd agent-backend && uvicorn main:app --port 8000")
    print("  3. Start the frontend:      cd frontend && npm run dev")
    print("=" * 60)

    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Setup AgentCore Gateway for Nexus Gaming")
    parser.add_argument("--region", default="us-east-1", help="AWS region")
    parser.add_argument("--api-url", default="http://172.31.43.221:8080", help="Gaming API base URL")
    args = parser.parse_args()
    setup_gateway(args.region, args.api_url)
