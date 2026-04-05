# 🎮 Gaming Microservice → AgentCore MCP Gateway Demo

This demo converts a traditional gaming REST microservice into an **Amazon Bedrock AgentCore MCP Gateway**, integrated with **AgentCore Identity** for inbound and outbound auth. Users log in via Cognito, chat with an AI agent (Strands + Claude Sonnet 4), and the agent calls gaming APIs through the MCP Gateway — all secured end-to-end.

## Architecture

![Architecture](architecture.png)

### End-to-End Auth Flow

1. **① User → Cognito** — `USER_PASSWORD_AUTH` → ID Token + Access Token
2. **② ID Token → AgentCore Identity** — `GetWorkloadAccessTokenForJWT` → Agent Token (bound to user)
3. **③ Agent → MCP Gateway** — Bearer JWT inbound auth → `tools/list`, `tools/call`
4. **④ Gateway → Gaming API** — HTTPS + `X-API-Key` header outbound auth via Token Vault

## Components

| Component | Description |
|-----------|-------------|
| `gaming-api/` | FastAPI REST microservice — 12 endpoints (players, inventory, matchmaking, leaderboards, guilds) with OpenAPI 3.0 spec |
| `agent-backend/` | FastAPI + Strands Agent + Bedrock Claude Sonnet 4 — orchestrates Cognito auth, AgentCore Identity token exchange, MCP Gateway connection |
| `frontend/` | React SPA — Cognito login, chat UI, auth flow visualization, MCP tool call display |
| `infra/` | Setup scripts — Cognito user pool, AgentCore Gateway, OpenAPI target, S3 + CloudFront (OAC), API Gateway HTTPS proxies, NLB, VPC Link |

## Deployment

### Frontend: S3 + CloudFront with OAC
- S3 bucket with **all public access blocked**
- CloudFront Origin Access Control (OAC) — only the distribution can read from S3
- `/api/*` routes to agent backend via API Gateway HTTPS proxy
- `/*` routes to S3 static assets

### Backend: EC2 + API Gateway + NLB + VPC Link
- Gaming API on `:8080`, Agent Backend on `:8000`
- API Gateway HTTP APIs provide HTTPS endpoints
- VPC Link + NLB for private connectivity from API Gateway to EC2

## Quick Start

### Prerequisites
- AWS account with Bedrock AgentCore access
- Python 3.10+, Node.js 18+
- AWS CLI configured (`aws configure`)

### Step 1: Start the Gaming Microservice
```bash
cd gaming-api
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8080
```

### Step 2: Deploy AgentCore Gateway
```bash
cd infra
pip install -r requirements.txt
python setup_gateway.py
```

### Step 3: Start the Agent Backend
```bash
cd agent-backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

### Step 4: Deploy Frontend to S3 + CloudFront
```bash
cd frontend && npm install && npm run build && cd ..
python infra/deploy_frontend.py
```

### Step 5: (Optional) Deploy Frontend to ECS
```bash
python infra/deploy_frontend_ecs.py
```

### Cleanup
```bash
cd infra && python cleanup.py
```

## MCP Tools (auto-generated from OpenAPI)

| Tool | Description |
|------|-------------|
| `getPlayerProfile` | Player stats, rank, achievements |
| `searchPlayers` | Search by username |
| `getPlayerInventory` | Items with equipped status |
| `equipItem` / `craftItem` | Inventory management |
| `findMatch` / `getMatchStatus` | Matchmaking queue |
| `listGameModes` | Available game modes |
| `getLeaderboard` / `getPlayerRanking` | Rankings |
| `getGuildInfo` / `getGuildMembers` | Guild data |

## Example Interactions

```
You: What's my player profile?
Agent: [calls getPlayerProfile] You're "ShadowBlade99", Level 42 Warrior with 15,230 XP...

You: Show my legendary items
Agent: [calls getPlayerInventory] Dragon Slayer Sword (⚔️450), Phoenix Shield (🛡️320), Titan's Gauntlets...

You: Find me a Battle Royale match
Agent: [calls findMatch] Match BR-7721 found! 98 players queued, estimated wait 12s...

You: Top 5 leaderboard
Agent: [calls getLeaderboard] 🥇 xXDarkLord420Xx (2847) 🥈 ShadowBlade99 (2654) 🥉 CelestialStorm (2598)...
```
