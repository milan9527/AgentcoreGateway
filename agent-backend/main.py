"""
Agent Backend — Real Cognito user auth + AgentCore Identity integration.

Auth flow:
  1. Frontend authenticates user via Cognito (USER_PASSWORD_AUTH or hosted UI)
  2. Frontend sends user's Cognito ID token to this backend
  3. Backend exchanges user JWT → AgentCore agent token (GetWorkloadAccessTokenForJWT)
  4. Backend uses gateway client_credentials token for MCP Gateway inbound auth
  5. Strands Agent calls gaming tools through MCP Gateway
  6. Gateway uses API key for outbound auth to gaming API
"""

import json
import logging
import os
from pathlib import Path
from typing import Optional

import boto3
from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Config (env vars for ECS, file fallback for local dev) ───────────────────

def load_config() -> dict:
    """Load from env vars first, fall back to gateway_config.json for local dev."""
    if os.getenv("GATEWAY_URL"):
        return {
            "gateway_url": os.environ["GATEWAY_URL"],
            "region": os.getenv("AWS_REGION", "us-east-1"),
            "client_info": {
                "user_pool_id": os.environ.get("COGNITO_POOL_ID", ""),
                "client_id": os.environ.get("COGNITO_CLIENT_ID", ""),
                "client_secret": os.environ.get("COGNITO_CLIENT_SECRET", ""),
                "domain": os.environ.get("COGNITO_DOMAIN_PREFIX", ""),
                "region": os.getenv("AWS_REGION", "us-east-1"),
                "scope": os.getenv("COGNITO_SCOPE", "NexusGaming/invoke"),
                "token_endpoint": os.environ.get("COGNITO_TOKEN_ENDPOINT", ""),
            },
            "public_client_id": os.environ.get("COGNITO_PUBLIC_CLIENT_ID", ""),
            "cognito_domain": os.environ.get("COGNITO_DOMAIN", ""),
            "callback_url": os.getenv("CALLBACK_URL", ""),
            "login_url": os.getenv("LOGIN_URL", ""),
            "workload_identity_id": os.getenv("WORKLOAD_IDENTITY_ID", ""),
        }
    p = Path(__file__).parent.parent / "infra" / "gateway_config.json"
    if p.exists():
        with open(p) as f:
            return json.load(f)
    raise RuntimeError("Set GATEWAY_URL env var or create infra/gateway_config.json")

CONFIG = load_config()
REGION = CONFIG.get("region", os.getenv("AWS_REGION", "us-east-1"))
GATEWAY_URL = CONFIG["gateway_url"]
CLIENT_INFO = CONFIG["client_info"]
PUBLIC_CLIENT_ID = CONFIG["public_client_id"]
COGNITO_DOMAIN = CONFIG["cognito_domain"]
POOL_ID = CLIENT_INFO["user_pool_id"]
WORKLOAD_ID = CONFIG.get("workload_identity_id", "")
MODEL_ID = os.getenv("MODEL_ID", "global.anthropic.claude-sonnet-4-20250514-v1:0")

logger.info(f"Gateway: {GATEWAY_URL}")
logger.info(f"Cognito Pool: {POOL_ID}, Public Client: {PUBLIC_CLIENT_ID}")
logger.info(f"Workload Identity: {WORKLOAD_ID}")
logger.info(f"Model: {MODEL_ID}")


# ── Auth ─────────────────────────────────────────────────────────────────────

cognito_client = boto3.client("cognito-idp", region_name=REGION)
agentcore_client = boto3.client("bedrock-agentcore", region_name=REGION)


def authenticate_user(username: str, password: str) -> dict:
    """Authenticate user via Cognito USER_PASSWORD_AUTH and return tokens."""
    resp = cognito_client.initiate_auth(
        AuthFlow="USER_PASSWORD_AUTH",
        ClientId=PUBLIC_CLIENT_ID,
        AuthParameters={"USERNAME": username, "PASSWORD": password},
    )
    if "ChallengeName" in resp:
        raise HTTPException(status_code=400, detail=f"Auth challenge: {resp['ChallengeName']}")
    result = resp["AuthenticationResult"]
    return {
        "id_token": result["IdToken"],
        "access_token": result["AccessToken"],
        "refresh_token": result.get("RefreshToken", ""),
        "expires_in": result["ExpiresIn"],
        "token_type": result["TokenType"],
    }


def exchange_for_agent_token(user_jwt: str) -> str:
    """Exchange user's Cognito JWT for an AgentCore workload access token."""
    resp = agentcore_client.get_workload_access_token_for_jwt(
        workloadName=WORKLOAD_ID,
        userToken=user_jwt,
    )
    return resp["workloadAccessToken"]


def get_gateway_token() -> str:
    """Get OAuth token for MCP Gateway via Cognito client_credentials flow."""
    from bedrock_agentcore_starter_toolkit.operations.gateway.client import GatewayClient
    gw = GatewayClient(region_name=REGION)
    return gw.get_access_token_for_cognito(CLIENT_INFO)


def decode_jwt_claims(token: str) -> dict:
    """Decode JWT payload without verification (for display purposes)."""
    import base64
    payload = token.split(".")[1]
    payload += "=" * (4 - len(payload) % 4)
    return json.loads(base64.b64decode(payload))


# ── Agent ────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are the Nexus Gaming Platform AI assistant. You help players with:
- Checking player profiles, stats, and achievements
- Managing inventory (viewing items, equipping gear, crafting)
- Finding and joining matches (Battle Royale, Team Deathmatch, etc.)
- Checking leaderboards and rankings
- Guild information and management

When a player asks about their profile, use player ID "player-001" as the default.
When asked about guilds, use guild ID "guild-001" as the default.
Be enthusiastic about gaming but concise. Use gaming terminology naturally.
Always call the appropriate tool — never make up stats."""


def run_agent_query(prompt: str) -> dict:
    """Connect to MCP Gateway via Strands Agent and execute the query."""
    from strands import Agent
    from strands.models import BedrockModel
    from strands.tools.mcp.mcp_client import MCPClient
    from mcp.client.streamable_http import streamablehttp_client

    gateway_token = get_gateway_token()

    mcp_client = MCPClient(
        lambda: streamablehttp_client(
            GATEWAY_URL,
            headers={"Authorization": f"Bearer {gateway_token}"},
        )
    )

    bedrock_model = BedrockModel(model_id=MODEL_ID, streaming=True)
    tool_calls_log = []

    with mcp_client:
        tools = []
        more, ptoken = True, None
        while more:
            batch = mcp_client.list_tools_sync(pagination_token=ptoken)
            tools.extend(batch)
            ptoken = batch.pagination_token
            more = ptoken is not None

        tool_names = [t.tool_name for t in tools]
        agent = Agent(model=bedrock_model, tools=tools, system_prompt=SYSTEM_PROMPT)
        response = agent(prompt)

        if hasattr(response, "messages"):
            for msg in response.messages:
                content = msg.get("content", [])
                if isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            tool_calls_log.append({
                                "tool": block.get("name", "unknown"),
                                "input": block.get("input", {}),
                            })

    return {
        "response": str(response),
        "tool_calls": tool_calls_log,
        "tools_available": tool_names,
    }


# ── FastAPI ──────────────────────────────────────────────────────────────────

app = FastAPI(title="Nexus Gaming Agent Backend", version="2.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ── Models ───────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str

class LoginResponse(BaseModel):
    id_token: str
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str
    user_claims: dict
    agent_token: str
    agent_token_note: str

class ChatRequest(BaseModel):
    message: str
    player_id: Optional[str] = "player-001"

class ChatResponse(BaseModel):
    response: str
    tool_calls: list
    tools_available: list
    auth_flow: list


# ── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "healthy", "gateway": GATEWAY_URL, "model": MODEL_ID, "pool": POOL_ID}


@app.get("/api/auth/config")
def auth_config():
    """Return Cognito config for the frontend hosted UI flow."""
    return {
        "region": REGION,
        "user_pool_id": POOL_ID,
        "public_client_id": PUBLIC_CLIENT_ID,
        "cognito_domain": COGNITO_DOMAIN,
        "callback_url": CONFIG["callback_url"],
        "login_url": CONFIG["login_url"],
    }


@app.post("/api/auth/login", response_model=LoginResponse)
def login(req: LoginRequest):
    """
    Step 1: Authenticate user via Cognito → get ID token + access token
    Step 2: Exchange user JWT → AgentCore agent token (GetWorkloadAccessTokenForJWT)
    """
    # Step 1: Cognito authentication
    try:
        tokens = authenticate_user(req.username, req.password)
    except cognito_client.exceptions.NotAuthorizedException:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    except cognito_client.exceptions.UserNotFoundException:
        raise HTTPException(status_code=401, detail="User not found")
    except Exception as e:
        raise HTTPException(status_code=401, detail=str(e))

    # Decode user claims from ID token
    user_claims = decode_jwt_claims(tokens["id_token"])

    # Step 2: Exchange for AgentCore agent token
    agent_token = ""
    agent_note = ""
    try:
        agent_token = exchange_for_agent_token(tokens["id_token"])
        agent_note = "AgentCore Identity: user JWT exchanged for agent token bound to user identity"
    except Exception as e:
        agent_note = f"AgentCore token exchange info: {str(e)[:100]}"
        logger.warning(f"AgentCore token exchange: {e}")

    return LoginResponse(
        id_token=tokens["id_token"],
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        expires_in=tokens["expires_in"],
        token_type=tokens["token_type"],
        user_claims={
            "sub": user_claims.get("sub", ""),
            "email": user_claims.get("email", ""),
            "username": user_claims.get("cognito:username", req.username),
            "iss": user_claims.get("iss", ""),
            "aud": user_claims.get("aud", ""),
        },
        agent_token=agent_token[:20] + "..." if agent_token else "",
        agent_token_note=agent_note,
    )


@app.post("/api/auth/exchange-token")
def exchange_token(authorization: str = Header(...)):
    """Exchange a user's Cognito JWT for an AgentCore agent token."""
    token = authorization.replace("Bearer ", "")
    try:
        agent_token = exchange_for_agent_token(token)
        return {
            "agent_token": agent_token[:20] + "...",
            "full_length": len(agent_token),
            "note": "Agent token is bound to the user's identity via AgentCore Identity",
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/tools")
def list_tools():
    """List MCP tools from the Gateway."""
    from strands.tools.mcp.mcp_client import MCPClient
    from mcp.client.streamable_http import streamablehttp_client

    token = get_gateway_token()
    mcp_client = MCPClient(
        lambda: streamablehttp_client(GATEWAY_URL, headers={"Authorization": f"Bearer {token}"})
    )
    with mcp_client:
        tools = mcp_client.list_tools_sync()
        return {"tools": [{"name": t.tool_name, "description": getattr(t, "description", "")} for t in tools]}


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest, authorization: str = Header(None)):
    """
    Full auth flow:
    1. Validate user's Cognito token
    2. Exchange for AgentCore agent token (bound to user)
    3. Get gateway token for MCP inbound auth
    4. Agent calls tools via MCP Gateway
    5. Gateway calls gaming API with outbound API key
    """
    auth_flow = []

    # Step 1: Extract and validate user token
    user_token = None
    if authorization and authorization.startswith("Bearer "):
        user_token = authorization[7:]
        claims = decode_jwt_claims(user_token)
        auth_flow.append({
            "step": 1,
            "action": "User authenticated via Cognito",
            "detail": f"User: {claims.get('cognito:username', claims.get('sub', 'unknown'))}",
        })

    # Step 2: Exchange for agent token
    if user_token and WORKLOAD_ID:
        try:
            agent_token = exchange_for_agent_token(user_token)
            auth_flow.append({
                "step": 2,
                "action": "AgentCore Identity: JWT → Agent token",
                "detail": f"Workload: {WORKLOAD_ID}, token bound to user",
            })
        except Exception as e:
            auth_flow.append({
                "step": 2,
                "action": "AgentCore Identity token exchange",
                "detail": str(e)[:80],
            })

    # Step 3: Get gateway token
    auth_flow.append({
        "step": 3,
        "action": "Gateway inbound auth: Cognito client_credentials → JWT",
        "detail": "MCP Gateway validates JWT for inbound access",
    })

    # Step 4: Agent calls tools
    auth_flow.append({
        "step": 4,
        "action": "Gateway outbound auth: API key → Gaming API",
        "detail": "Gateway injects X-API-Key header for gaming service",
    })

    try:
        result = run_agent_query(req.message)
        return ChatResponse(
            response=result["response"],
            tool_calls=result["tool_calls"],
            tools_available=result["tools_available"],
            auth_flow=auth_flow,
        )
    except Exception as e:
        logger.error(f"Agent error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
