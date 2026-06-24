from fastapi.responses import HTMLResponse
from fastapi import FastAPI
import requests
from datetime import date, timedelta

app = FastAPI()

PHILLIES_ID = 143
BASE_URL = "https://statsapi.mlb.com/api/v1"


def get_json(url, params=None):
    response = requests.get(url, params=params, timeout=20)
    response.raise_for_status()
    return response.json()


def safe_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def get_today_phillies_game():
    today = date.today()

    data = get_json(
        f"{BASE_URL}/schedule",
        {
            "sportId": 1,
            "teamId": PHILLIES_ID,
            "startDate": today.isoformat(),
            "endDate": today.isoformat(),
            "hydrate": "probablePitcher"
        }
    )

    for day in data.get("dates", []):
        for game in day.get("games", []):
            return game

    return None


def get_pitcher_stats(pitcher_id):
    if not pitcher_id:
        return {"era": None, "whip": None}

    data = get_json(
        f"{BASE_URL}/people/{pitcher_id}/stats",
        {"stats": "season", "group": "pitching"}
    )

    try:
        stat = data["stats"][0]["splits"][0]["stat"]
        return {
            "era": safe_float(stat.get("era")),
            "whip": safe_float(stat.get("whip"))
        }
    except (KeyError, IndexError):
        return {"era": None, "whip": None}


def get_team_ops(team_id, start_date, end_date):
    data = get_json(
        f"{BASE_URL}/teams/{team_id}/stats",
        {
            "stats": "byDateRange",
            "group": "hitting",
            "startDate": start_date,
            "endDate": end_date
        }
    )

    try:
        return safe_float(data["stats"][0]["splits"][0]["stat"].get("ops"))
    except (KeyError, IndexError):
        return None


def get_roster_hitters(team_id):
    data = get_json(
        f"{BASE_URL}/teams/{team_id}/roster",
        {"rosterType": "active"}
    )

    hitters = []

    for item in data.get("roster", []):
        person = item.get("person", {})
        position = item.get("position", {}).get("abbreviation", "")

        if position != "P":
            hitters.append({
                "id": person.get("id"),
                "name": person.get("fullName")
            })

    return hitters


def get_player_ops(player_id, start_date=None, end_date=None):
    params = {"group": "hitting"}

    if start_date and end_date:
        params["stats"] = "byDateRange"
        params["startDate"] = start_date
        params["endDate"] = end_date
    else:
        params["stats"] = "season"

    data = get_json(f"{BASE_URL}/people/{player_id}/stats", params)

    try:
        return safe_float(data["stats"][0]["splits"][0]["stat"].get("ops"))
    except (KeyError, IndexError):
        return None


def get_top_5_hitter_heat(team_id):
    today = date.today()
    recent_start = today - timedelta(days=7)

    hitters = get_roster_hitters(team_id)
    season_ops_list = []

    for hitter in hitters:
        season_ops = get_player_ops(hitter["id"])

        if season_ops is not None:
            season_ops_list.append({
                "id": hitter["id"],
                "name": hitter["name"],
                "season_ops": season_ops
            })

    top_5 = sorted(
        season_ops_list,
        key=lambda x: x["season_ops"],
        reverse=True
    )[:5]

    recent_ops_values = []

    for hitter in top_5:
        recent_ops = get_player_ops(
            hitter["id"],
            recent_start.isoformat(),
            today.isoformat()
        )

        if recent_ops is not None:
            recent_ops_values.append(recent_ops)

    if recent_ops_values:
        top_5_recent_ops = sum(recent_ops_values) / len(recent_ops_values)
    else:
        top_5_recent_ops = None

    return top_5_recent_ops, top_5


def get_bullpen_pitch_count_last_3_days(team_id):
    today = date.today()
    start_date = today - timedelta(days=3)
    end_date = today - timedelta(days=1)

    data = get_json(
        f"{BASE_URL}/schedule",
        {
            "sportId": 1,
            "teamId": team_id,
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat()
        }
    )

    total_bullpen_pitches = 0
    games_counted = 0

    for day in data.get("dates", []):
        for game in day.get("games", []):
            game_pk = game.get("gamePk")
            if not game_pk:
                continue

            boxscore = get_json(f"{BASE_URL}/game/{game_pk}/boxscore")

            if boxscore["teams"]["home"]["team"]["id"] == team_id:
                team_box = boxscore["teams"]["home"]
            else:
                team_box = boxscore["teams"]["away"]

            pitcher_ids = team_box.get("pitchers", [])

            # Rough assumption: first listed pitcher is the starter.
            bullpen_ids = pitcher_ids[1:]

            for pitcher_id in bullpen_ids:
                player_key = f"ID{pitcher_id}"
                player = team_box["players"].get(player_key, {})
                pitching_stats = player.get("stats", {}).get("pitching", {})

                pitches = pitching_stats.get("pitchesThrown")

                if pitches is not None:
                    total_bullpen_pitches += int(pitches)

            games_counted += 1

    return {
        "bullpen_pitches_last_3_days": total_bullpen_pitches,
        "games_counted": games_counted
    }


def estimate_win_probability(
    phillies_record_pct,
    opponent_record_pct,
    phillies_era,
    opponent_era,
    phillies_whip,
    opponent_whip,
    phillies_ops_recent,
    opponent_ops_recent,
    phillies_top5_ops,
    opponent_top5_ops,
    phillies_bullpen_pitches,
    opponent_bullpen_pitches,
    is_home
):
    probability = 0.50
    factors = []

    def add_factor(name, adjustment):
        nonlocal probability
        probability += adjustment
        factors.append({
            "factor": name,
            "impact_percentage_points": round(adjustment * 100, 1)
        })

    # 1. Team quality
    record_edge = phillies_record_pct - opponent_record_pct
    add_factor("Team record edge", record_edge * 0.30)

    # 2. Home field
    add_factor("Home/away", 0.03 if is_home else -0.03)

    # 3. Starting pitcher ERA
    if phillies_era is not None and opponent_era is not None:
        era_edge = opponent_era - phillies_era
        add_factor("Starting pitcher ERA edge", era_edge * 0.025)

    # 4. Starting pitcher WHIP
    if phillies_whip is not None and opponent_whip is not None:
        whip_edge = opponent_whip - phillies_whip
        add_factor("Starting pitcher WHIP edge", whip_edge * 0.08)

    # 5. Recent team OPS
    if phillies_ops_recent is not None and opponent_ops_recent is not None:
        ops_edge = phillies_ops_recent - opponent_ops_recent
        add_factor("Recent team OPS edge", ops_edge * 0.30)

    # 6. Top 5 hitter heat
    if phillies_top5_ops is not None and opponent_top5_ops is not None:
        top5_edge = phillies_top5_ops - opponent_top5_ops
        add_factor("Top 5 hitter heat edge", top5_edge * 0.20)

    # 7. Bullpen fatigue
    if phillies_bullpen_pitches is not None and opponent_bullpen_pitches is not None:
        bullpen_edge = opponent_bullpen_pitches - phillies_bullpen_pitches
        bullpen_adjustment = bullpen_edge * 0.0004
        bullpen_adjustment = max(-0.05, min(0.05, bullpen_adjustment))
        add_factor("Bullpen freshness edge", bullpen_adjustment)

    probability = max(0.10, min(0.90, probability))

    return round(probability * 100, 1), factors


@app.get("/")
def home():
    return {
        "message": "Welcome to Phightins' Phorecast",
        "endpoints": ["/today"]
    }


@app.get("/today")
def today():
    game = get_today_phillies_game()

    if game is None:
        return {
            "title": "Today's Phightins' Phorecast",
            "message": "No Phillies game today."
        }

    away = game["teams"]["away"]
    home = game["teams"]["home"]

    away_team = away["team"]
    home_team = home["team"]

    is_home = home_team["id"] == PHILLIES_ID

    phillies_data = home if is_home else away
    opponent_data = away if is_home else home

    opponent_team = opponent_data["team"]

    phillies_wins = phillies_data["leagueRecord"]["wins"]
    phillies_losses = phillies_data["leagueRecord"]["losses"]
    opponent_wins = opponent_data["leagueRecord"]["wins"]
    opponent_losses = opponent_data["leagueRecord"]["losses"]

    phillies_record_pct = phillies_wins / (phillies_wins + phillies_losses)
    opponent_record_pct = opponent_wins / (opponent_wins + opponent_losses)

    phillies_pitcher = phillies_data.get("probablePitcher", {})
    opponent_pitcher = opponent_data.get("probablePitcher", {})

    phillies_pitcher_stats = get_pitcher_stats(phillies_pitcher.get("id"))
    opponent_pitcher_stats = get_pitcher_stats(opponent_pitcher.get("id"))

    today_date = date.today()
    recent_start = today_date - timedelta(days=14)

    phillies_ops_recent = get_team_ops(
        PHILLIES_ID,
        recent_start.isoformat(),
        today_date.isoformat()
    )

    opponent_ops_recent = get_team_ops(
        opponent_team["id"],
        recent_start.isoformat(),
        today_date.isoformat()
    )

    phillies_top5_ops, phillies_top5 = get_top_5_hitter_heat(PHILLIES_ID)
    opponent_top5_ops, opponent_top5 = get_top_5_hitter_heat(opponent_team["id"])

    phillies_bullpen = get_bullpen_pitch_count_last_3_days(PHILLIES_ID)
    opponent_bullpen = get_bullpen_pitch_count_last_3_days(opponent_team["id"])

    win_probability, factors = estimate_win_probability(
        phillies_record_pct,
        opponent_record_pct,
        phillies_pitcher_stats["era"],
        opponent_pitcher_stats["era"],
        phillies_pitcher_stats["whip"],
        opponent_pitcher_stats["whip"],
        phillies_ops_recent,
        opponent_ops_recent,
        phillies_top5_ops,
        opponent_top5_ops,
        phillies_bullpen["bullpen_pitches_last_3_days"],
        opponent_bullpen["bullpen_pitches_last_3_days"],
        is_home
    )

    return {
        "title": "Today's Phightins' Phorecast",
        "game": {
            "matchup": f"{away_team['name']} at {home_team['name']}",
            "game_time": game["gameDate"],
            "location": "Home" if is_home else "Away",
            "status": game["status"]["detailedState"]
        },
        "opponent": opponent_team["name"],
        "win_probability": win_probability,
        "starting_pitchers": {
            "phillies": {
                "name": phillies_pitcher.get("fullName", "TBD"),
                "era": phillies_pitcher_stats["era"],
                "whip": phillies_pitcher_stats["whip"]
            },
            "opponent": {
                "name": opponent_pitcher.get("fullName", "TBD"),
                "era": opponent_pitcher_stats["era"],
                "whip": opponent_pitcher_stats["whip"]
            }
        },
        "records": {
            "phillies": {
                "wins": phillies_wins,
                "losses": phillies_losses,
                "win_pct": round(phillies_record_pct, 3)
            },
            "opponent": {
                "wins": opponent_wins,
                "losses": opponent_losses,
                "win_pct": round(opponent_record_pct, 3)
            }
        },
        "recent_offense": {
            "phillies_ops_last_approx_10_games": phillies_ops_recent,
            "opponent_ops_last_approx_10_games": opponent_ops_recent
        },
        "top_5_hitter_heat": {
            "phillies_top5_recent_ops": phillies_top5_ops,
            "opponent_top5_recent_ops": opponent_top5_ops,
            "phillies_top5_hitters_by_season_ops": phillies_top5,
            "opponent_top5_hitters_by_season_ops": opponent_top5
        },
        "bullpen": {
            "phillies": phillies_bullpen,
            "opponent": opponent_bullpen
        },
        "factors": factors
    }
@app.get("/phorecast", response_class=HTMLResponse)
def phorecast_page():
    data = today()

    if "message" in data:
        return f"""
        <html>
            <body>
                <h1>⚾ Phightins' Phorecast</h1>
                <p>{data["message"]}</p>
            </body>
        </html>
        """

    win_probability = data["win_probability"]
    game = data["game"]
    pitchers = data["starting_pitchers"]
    records = data["records"]
    recent = data["recent_offense"]
    top5 = data["top_5_hitter_heat"]
    bullpen = data["bullpen"]
    factors = data["factors"]

    sorted_factors = sorted(
        factors,
        key=lambda x: abs(x["impact_percentage_points"]),
        reverse=True
    )

    factor_html = ""

    for factor in sorted_factors:
        impact = factor["impact_percentage_points"]
        sign = "+" if impact >= 0 else ""
        css_class = "positive" if impact >= 0 else "negative"

        factor_html += f"""
        <div class="factor {css_class}">
            <span>{factor["factor"]}</span>
            <strong>{sign}{impact}%</strong>
        </div>
        """

    return f"""
    <html>
    <head>
        <title>Phightins' Phorecast</title>
        <style>
            body {{
                margin: 0;
                font-family: Arial, sans-serif;
                background: #f4f4f4;
                color: #222;
            }}

            .container {{
                max-width: 800px;
                margin: 30px auto;
                padding: 20px;
            }}

            .card {{
                background: white;
                border-radius: 18px;
                padding: 24px;
                margin-bottom: 20px;
                box-shadow: 0 6px 18px rgba(0,0,0,0.12);
            }}

            .header {{
                background: #c8102e;
                color: white;
                text-align: center;
            }}

            .title {{
                font-size: 34px;
                font-weight: bold;
                margin-bottom: 8px;
            }}

            .subtitle {{
                font-size: 18px;
                opacity: 0.95;
            }}

            .probability {{
                text-align: center;
                font-size: 72px;
                font-weight: bold;
                color: #c8102e;
                margin: 10px 0;
            }}

            .label {{
                text-align: center;
                font-size: 18px;
                color: #555;
            }}

            .grid {{
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: 16px;
            }}

            .small-title {{
                font-size: 22px;
                font-weight: bold;
                margin-bottom: 12px;
                color: #c8102e;
            }}

            .stat-row {{
                display: flex;
                justify-content: space-between;
                border-bottom: 1px solid #eee;
                padding: 8px 0;
            }}

            .factor {{
                display: flex;
                justify-content: space-between;
                padding: 12px;
                border-radius: 10px;
                margin-bottom: 10px;
                font-size: 16px;
            }}

            .positive {{
                background: #e8f6ee;
                color: #116b35;
            }}

            .negative {{
                background: #fdecec;
                color: #9b1c1c;
            }}

            .footer {{
                text-align: center;
                color: #777;
                font-size: 14px;
                margin-top: 20px;
            }}

            @media (max-width: 700px) {{
                .grid {{
                    grid-template-columns: 1fr;
                }}

                .probability {{
                    font-size: 56px;
                }}

                .title {{
                    font-size: 28px;
                }}
            }}
        </style>
    </head>

    <body>
        <div class="container">

            <div class="card header">
                <div class="title">⚾ Phightins' Phorecast</div>
                <div class="subtitle">{game["matchup"]}</div>
                <div class="subtitle">{game["game_time"]} • {game["location"]}</div>
            </div>

            <div class="card">
                <div class="label">Phillies win probability</div>
                <div class="probability">{win_probability}%</div>
            </div>

            <div class="grid">
                <div class="card">
                    <div class="small-title">Starting Pitchers</div>
                    <div class="stat-row">
                        <span>Phillies</span>
                        <strong>{pitchers["phillies"]["name"]}</strong>
                    </div>
                    <div class="stat-row">
                        <span>ERA / WHIP</span>
                        <strong>{pitchers["phillies"]["era"]} / {pitchers["phillies"]["whip"]}</strong>
                    </div>
                    <div class="stat-row">
                        <span>Opponent</span>
                        <strong>{pitchers["opponent"]["name"]}</strong>
                    </div>
                    <div class="stat-row">
                        <span>ERA / WHIP</span>
                        <strong>{pitchers["opponent"]["era"]} / {pitchers["opponent"]["whip"]}</strong>
                    </div>
                </div>

                <div class="card">
                    <div class="small-title">Records</div>
                    <div class="stat-row">
                        <span>Phillies</span>
                        <strong>{records["phillies"]["wins"]}-{records["phillies"]["losses"]}</strong>
                    </div>
                    <div class="stat-row">
                        <span>Opponent</span>
                        <strong>{records["opponent"]["wins"]}-{records["opponent"]["losses"]}</strong>
                    </div>
                </div>
            </div>

            <div class="grid">
                <div class="card">
                    <div class="small-title">Recent Offense</div>
                    <div class="stat-row">
                        <span>Phillies OPS</span>
                        <strong>{recent["phillies_ops_last_approx_10_games"]}</strong>
                    </div>
                    <div class="stat-row">
                        <span>Opponent OPS</span>
                        <strong>{recent["opponent_ops_last_approx_10_games"]}</strong>
                    </div>
                    <div class="stat-row">
                        <span>Phillies Top 5 Heat</span>
                        <strong>{round(top5["phillies_top5_recent_ops"], 3)}</strong>
                    </div>
                    <div class="stat-row">
                        <span>Opponent Top 5 Heat</span>
                        <strong>{round(top5["opponent_top5_recent_ops"], 3)}</strong>
                    </div>
                </div>

                <div class="card">
                    <div class="small-title">Bullpen</div>
                    <div class="stat-row">
                        <span>Phillies pitches last 3 days</span>
                        <strong>{bullpen["phillies"]["bullpen_pitches_last_3_days"]}</strong>
                    </div>
                    <div class="stat-row">
                        <span>Opponent pitches last 3 days</span>
                        <strong>{bullpen["opponent"]["bullpen_pitches_last_3_days"]}</strong>
                    </div>
                </div>
            </div>

            <div class="card">
                <div class="small-title">Why?</div>
                {factor_html}
            </div>

            <div class="footer">
                Built by Phightins' Phorecast • Model v0.1
            </div>

        </div>
    </body>
    </html>
    """
