"""
Cleanup script: Removes all AgentCore Gateway resources created by setup_gateway.py.
"""

import json
from pathlib import Path
from bedrock_agentcore_starter_toolkit.operations.gateway.client import GatewayClient

config_path = Path(__file__).parent / "gateway_config.json"

try:
    with open(config_path) as f:
        config = json.load(f)
except FileNotFoundError:
    print("❌ gateway_config.json not found. Nothing to clean up.")
    exit(1)

print("🧹 Cleaning up Nexus Gaming Gateway resources...")
client = GatewayClient(region_name=config["region"])
client.cleanup_gateway(config["gateway_id"], config["client_info"])
config_path.unlink(missing_ok=True)
print("✅ Cleanup complete!")
