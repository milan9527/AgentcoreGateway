"""
Gaming Microservice — REST API with OpenAPI spec.
This is the "legacy" service that gets converted into MCP tools via AgentCore Gateway.
"""

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import random
import time
import uuid

app = FastAPI(
    title="Nexus Gaming Platform API",
    description="Backend API for the Nexus Gaming Platform — player profiles, inventory, matchmaking, leaderboards, and guilds.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

API_KEY = "nexus-gaming-api-key-2024"


def verify_api_key(x_api_key: str = Header(None)):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


# ── Mock Data ────────────────────────────────────────────────────────────────

PLAYERS = {
    "player-001": {
        "player_id": "player-001",
        "username": "ShadowBlade99",
        "level": 42,
        "xp": 15230,
        "xp_to_next_level": 18000,
        "class": "Warrior",
        "rank": "Diamond III",
        "wins": 312,
        "losses": 198,
        "win_rate": 0.612,
        "playtime_hours": 847,
        "achievements": ["First Blood", "Dragon Slayer", "100 Win Streak", "Legendary Crafter"],
        "created_at": "2023-01-15T10:30:00Z",
    },
    "player-002": {
        "player_id": "player-002",
        "username": "ArcanePhoenix",
        "level": 38,
        "xp": 11450,
        "xp_to_next_level": 14000,
        "class": "Mage",
        "rank": "Platinum I",
        "wins": 245,
        "losses": 210,
        "win_rate": 0.538,
        "playtime_hours": 623,
        "achievements": ["Spell Master", "Phoenix Rising", "50 Win Streak"],
        "created_at": "2023-03-22T14:15:00Z",
    },
}

INVENTORIES = {
    "player-001": [
        {"item_id": "item-101", "name": "Dragon Slayer Sword", "rarity": "Legendary", "type": "Weapon", "damage": 450, "equipped": True, "level_req": 40},
        {"item_id": "item-102", "name": "Phoenix Shield", "rarity": "Legendary", "type": "Shield", "defense": 320, "equipped": True, "level_req": 35},
        {"item_id": "item-103", "name": "Shadow Cloak", "rarity": "Epic", "type": "Armor", "defense": 180, "equipped": True, "level_req": 30},
        {"item_id": "item-104", "name": "Health Potion", "rarity": "Common", "type": "Consumable", "heal_amount": 500, "equipped": False, "quantity": 15},
        {"item_id": "item-105", "name": "Titan's Gauntlets", "rarity": "Legendary", "type": "Gloves", "damage": 120, "defense": 90, "equipped": False, "level_req": 38},
        {"item_id": "item-106", "name": "Mana Crystal", "rarity": "Rare", "type": "Consumable", "mana_restore": 300, "equipped": False, "quantity": 8},
    ],
    "player-002": [
        {"item_id": "item-201", "name": "Staff of Eternity", "rarity": "Legendary", "type": "Weapon", "damage": 380, "magic_power": 500, "equipped": True, "level_req": 36},
        {"item_id": "item-202", "name": "Arcane Robes", "rarity": "Epic", "type": "Armor", "defense": 120, "magic_resist": 250, "equipped": True, "level_req": 32},
    ],
}

LEADERBOARD = [
    {"rank": 1, "username": "xXDarkLord420Xx", "level": 50, "rating": 2847, "wins": 523, "class": "Assassin"},
    {"rank": 2, "username": "ShadowBlade99", "level": 42, "rating": 2654, "wins": 312, "class": "Warrior"},
    {"rank": 3, "username": "CelestialStorm", "level": 48, "rating": 2598, "wins": 478, "class": "Mage"},
    {"rank": 4, "username": "IronFistKing", "level": 45, "rating": 2501, "wins": 401, "class": "Tank"},
    {"rank": 5, "username": "ArcanePhoenix", "level": 38, "rating": 2345, "wins": 245, "class": "Mage"},
    {"rank": 6, "username": "NightHunter77", "level": 44, "rating": 2290, "wins": 389, "class": "Ranger"},
    {"rank": 7, "username": "BlazeFury", "level": 41, "rating": 2210, "wins": 356, "class": "Warrior"},
    {"rank": 8, "username": "FrostQueen", "level": 43, "rating": 2180, "wins": 367, "class": "Mage"},
    {"rank": 9, "username": "ThunderGod", "level": 40, "rating": 2150, "wins": 334, "class": "Tank"},
    {"rank": 10, "username": "VoidWalker", "level": 39, "rating": 2100, "wins": 298, "class": "Assassin"},
]

GUILDS = {
    "guild-001": {
        "guild_id": "guild-001",
        "name": "Order of the Phoenix",
        "level": 15,
        "members_count": 48,
        "max_members": 50,
        "leader": "ShadowBlade99",
        "created_at": "2023-02-01T00:00:00Z",
        "description": "Elite PvP guild focused on ranked conquest.",
        "members": [
            {"username": "ShadowBlade99", "role": "Leader", "level": 42, "joined": "2023-02-01"},
            {"username": "ArcanePhoenix", "role": "Officer", "level": 38, "joined": "2023-02-15"},
            {"username": "BlazeFury", "role": "Member", "level": 41, "joined": "2023-03-10"},
            {"username": "FrostQueen", "role": "Member", "level": 43, "joined": "2023-04-01"},
        ],
    }
}

GAME_MODES = ["Battle Royale", "Team Deathmatch", "Capture the Flag", "Ranked Arena", "Dungeon Raid"]


# ── Player Endpoints ─────────────────────────────────────────────────────────

@app.get("/api/v1/players/{player_id}", summary="Get player profile", tags=["Players"],
         description="Retrieve detailed player profile including stats, rank, achievements, and playtime.")
def get_player_profile(player_id: str, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    player = PLAYERS.get(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    return player


@app.get("/api/v1/players", summary="Search players by username", tags=["Players"],
         description="Search for players by username. Returns matching player profiles.")
def search_players(username: str = Query(..., description="Username to search for"), x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    results = [p for p in PLAYERS.values() if username.lower() in p["username"].lower()]
    return {"results": results, "count": len(results)}


# ── Inventory Endpoints ──────────────────────────────────────────────────────

@app.get("/api/v1/players/{player_id}/inventory", summary="Get player inventory", tags=["Inventory"],
         description="List all items in a player's inventory, including equipped status and item stats.")
def get_inventory(player_id: str, rarity: Optional[str] = Query(None, description="Filter by rarity: Common, Rare, Epic, Legendary"),
                  x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    items = INVENTORIES.get(player_id, [])
    if rarity:
        items = [i for i in items if i["rarity"].lower() == rarity.lower()]
    return {"player_id": player_id, "items": items, "total_items": len(items)}


class EquipRequest(BaseModel):
    item_id: str


@app.post("/api/v1/players/{player_id}/inventory/equip", summary="Equip an item", tags=["Inventory"],
          description="Equip an item from the player's inventory. The item must meet level requirements.")
def equip_item(player_id: str, req: EquipRequest, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    items = INVENTORIES.get(player_id, [])
    item = next((i for i in items if i["item_id"] == req.item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found in inventory")
    item["equipped"] = True
    return {"message": f"Equipped {item['name']}", "item": item}


class CraftRequest(BaseModel):
    recipe_name: str


@app.post("/api/v1/players/{player_id}/inventory/craft", summary="Craft a new item", tags=["Inventory"],
          description="Craft a new item using a recipe. Consumes required materials from inventory.")
def craft_item(player_id: str, req: CraftRequest, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    crafted = {
        "item_id": f"item-{uuid.uuid4().hex[:6]}",
        "name": req.recipe_name,
        "rarity": random.choice(["Rare", "Epic", "Legendary"]),
        "type": "Weapon",
        "damage": random.randint(100, 400),
        "equipped": False,
        "level_req": random.randint(20, 45),
    }
    return {"message": f"Crafted {crafted['name']}!", "item": crafted}


# ── Matchmaking Endpoints ────────────────────────────────────────────────────

class MatchRequest(BaseModel):
    player_id: str
    game_mode: str
    rank_range: Optional[str] = None


@app.post("/api/v1/matchmaking/find", summary="Find a match", tags=["Matchmaking"],
          description="Queue a player for matchmaking in a specific game mode. Supports ranked and casual modes.")
def find_match(req: MatchRequest, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    if req.game_mode not in GAME_MODES:
        raise HTTPException(status_code=400, detail=f"Invalid game mode. Available: {GAME_MODES}")
    match_id = f"{req.game_mode[:2].upper()}-{random.randint(1000, 9999)}"
    return {
        "match_id": match_id,
        "game_mode": req.game_mode,
        "status": "searching",
        "estimated_wait_seconds": random.randint(5, 45),
        "players_in_queue": random.randint(20, 150),
        "player_id": req.player_id,
    }


@app.get("/api/v1/matchmaking/status/{match_id}", summary="Check match status", tags=["Matchmaking"],
         description="Check the current status of a matchmaking request.")
def match_status(match_id: str, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    statuses = ["searching", "found", "loading", "in_progress"]
    return {
        "match_id": match_id,
        "status": random.choice(statuses),
        "players_found": random.randint(2, 100),
        "map": random.choice(["Crimson Fortress", "Frozen Tundra", "Neon City", "Shadow Realm", "Dragon's Peak"]),
        "server_region": "us-east-1",
    }


@app.get("/api/v1/matchmaking/modes", summary="List available game modes", tags=["Matchmaking"],
         description="Get all available game modes for matchmaking.")
def list_game_modes(x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    return {"game_modes": GAME_MODES}


# ── Leaderboard Endpoints ────────────────────────────────────────────────────

@app.get("/api/v1/leaderboard", summary="Get global leaderboard", tags=["Leaderboard"],
         description="Retrieve the global leaderboard. Optionally filter by class and limit results.")
def get_leaderboard(
    limit: int = Query(10, description="Number of entries to return", ge=1, le=100),
    player_class: Optional[str] = Query(None, description="Filter by class: Warrior, Mage, Assassin, Tank, Ranger"),
    x_api_key: str = Header(None),
):
    verify_api_key(x_api_key)
    board = LEADERBOARD
    if player_class:
        board = [e for e in board if e["class"].lower() == player_class.lower()]
    return {"leaderboard": board[:limit], "total_entries": len(board)}


@app.get("/api/v1/leaderboard/player/{username}", summary="Get player ranking", tags=["Leaderboard"],
         description="Get a specific player's position on the leaderboard.")
def get_player_ranking(username: str, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    entry = next((e for e in LEADERBOARD if e["username"].lower() == username.lower()), None)
    if not entry:
        raise HTTPException(status_code=404, detail="Player not found on leaderboard")
    return entry


# ── Guild Endpoints ──────────────────────────────────────────────────────────

@app.get("/api/v1/guilds/{guild_id}", summary="Get guild info", tags=["Guilds"],
         description="Retrieve guild details including members, level, and description.")
def get_guild(guild_id: str, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    guild = GUILDS.get(guild_id)
    if not guild:
        raise HTTPException(status_code=404, detail="Guild not found")
    return guild


@app.get("/api/v1/guilds/{guild_id}/members", summary="List guild members", tags=["Guilds"],
         description="List all members of a guild with their roles and levels.")
def get_guild_members(guild_id: str, x_api_key: str = Header(None)):
    verify_api_key(x_api_key)
    guild = GUILDS.get(guild_id)
    if not guild:
        raise HTTPException(status_code=404, detail="Guild not found")
    return {"guild_id": guild_id, "guild_name": guild["name"], "members": guild["members"]}


# ── Health Check ─────────────────────────────────────────────────────────────

@app.get("/health", summary="Health check", tags=["System"])
def health_check():
    return {"status": "healthy", "service": "nexus-gaming-api", "version": "1.0.0"}
