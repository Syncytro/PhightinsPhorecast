import requests
from datetime import date, timedelta

PHILLIES_ID = 143
NATIONALS_ID = 120
TARGET_DATE = date(2026, 6, 23)

BASE_URL = "https://statsapi.mlb.com/api/v1"


def get_json(url, params=None):
    response = requests.get(url, params=params, timeout=15)
    response.raise_for_status()
    return response.json()


def safe_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def get_phillies_nationals_game():
    data = get_json(
        f"{BASE_URL}/schedule",
        {
            "sportId": 1,
            "teamId": PHILLIES_ID,
            "startDate": TARGET_DATE.isoformat(),
            "endDate": TARGET_DATE.isoformat(),
            "hydrate": "probablePitcher"
        }
    )

    for day in data.get("dates", []):
        for game in day.get("games", []):
            away_id = game["teams"]["away"]["team"]["id"]
            home_id = game["teams"]["home"]["team"]["id"]

            if {away_id, home_id} == {PHILLIES_ID, NATIONALS_ID}:
                return game

    return None


def get_pitcher_stats(pitcher_id):
    if not pitcher_id:
        return {
            "era": None,
            "whip": None,
            "innings_pitched": None
        }

    data = get_json(
        f"{BASE_URL}/people/{pitcher_id}/stats",
        {
            "stats": "season",
            "group": "pitching"
        }
    )

    try:
        stat = data["stats"][0]["splits"][0]["stat"]
        return {
            "era": safe_float(stat.get("era")),
            "whip": safe_float(stat.get("whip")),
            "innings_pitched": safe_float(stat.get("inningsPitched"))
        }
    except (KeyError, IndexError):
        return {
            "era": None,
            "whip": None,
            "innings_pitched": None
        }


def get_team_hitting_ops(team_id, start_date, end_date):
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


def get_roster_player_ids(team_id):
    data = get_json(
        f"{BASE_URL}/teams/{team_id}/roster",
        {"rosterType": "active"}
    )

    players = []

    for item in data.get("roster", []):
        person = item.get("person", {})
        position = item.get("position", {}).get("abbreviation", "")

        if position != "P":
            players.append({
                "id": person.get("id"),
                "name": person.get("fullName")
            })

    return players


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
    last_5_start = TARGET_DATE - timedelta(days=7)

    players = get_roster_player_ids(team_id)
    season_ops_list = []

    for player in players:
        season_ops = get_player_ops(player["id"])

        if season_ops is not None:
            season_ops_list.append({
                "id": player["id"],
                "name": player["name"],
                "season_ops": season_ops
            })

    top_5 = sorted(
        season_ops_list,
        key=lambda x: x["season_ops"],
        reverse=True
    )[:5]

    recent_ops_values = []

    for player in top_5:
        recent_ops = get_player_ops(
            player["id"],
            last_5_start.isoformat(),
            TARGET_DATE.isoformat()
        )

        if recent_ops is not None:
            recent_ops_values.append(recent_ops)

    if recent_ops_values:
        top_5_recent_ops = sum(recent_ops_values) / len(recent_ops_values)
    else:
        top_5_recent_ops = None

    return top_5_recent_ops, top_5


def estimate_win_probability(
    phillies_record_pct,
    nationals_record_pct,
    phillies_pitcher_stats,
    nationals_pitcher_stats,
    phillies_ops_last_10,
    nationals_ops_last_10,
    phillies_top5_ops_last5,
    nationals_top5_ops_last5,
    is_home
):
    probability = 0.50
    factors = []

    record_edge = phillies_record_pct - nationals_record_pct
    record_adjustment = record_edge * 0.35
    probability += record_adjustment
    factors.append(("Team record edge", record_adjustment))

    home_adjustment = 0.03 if is_home else -0.03
    probability += home_adjustment
    factors.append(("Home/away", home_adjustment))

    phillies_era = phillies_pitcher_stats["era"]
    nationals_era = nationals_pitcher_stats["era"]

    if phillies_era is not None and nationals_era is not None:
        era_edge = nationals_era - phillies_era
        era_adjustment = era_edge * 0.025
        probability += era_adjustment
        factors.append(("Starting pitcher ERA edge", era_adjustment))

    phillies_whip = phillies_pitcher_stats["whip"]
    nationals_whip = nationals_pitcher_stats["whip"]

    if phillies_whip is not None and nationals_whip is not None:
        whip_edge = nationals_whip - phillies_whip
        whip_adjustment = whip_edge * 0.08
        probability += whip_adjustment
        factors.append(("Starting pitcher WHIP edge", whip_adjustment))

    if phillies_ops_last_10 is not None and nationals_ops_last_10 is not None:
        ops_edge = phillies_ops_last_10 - nationals_ops_last_10
        ops_adjustment = ops_edge * 0.30
        probability += ops_adjustment
        factors.append(("Team OPS recent form edge", ops_adjustment))

    if phillies_top5_ops_last5 is not None and nationals_top5_ops_last5 is not None:
        top5_edge = phillies_top5_ops_last5 - nationals_top5_ops_last5
        top5_adjustment = top5_edge * 0.20
        probability += top5_adjustment
        factors.append(("Top 5 hitter heat edge", top5_adjustment))

    probability = max(0.10, min(0.90, probability))

    return probability, factors


def print_factor_line(name, adjustment):
    sign = "+" if adjustment >= 0 else "-"
    print(f"{sign}{abs(adjustment * 100):.1f}% {name}")


def main():
    print("⚾ PHIGHTINS' PHORECAST ⚾")
    print("Phillies vs Nationals")
    print("Target Date: 2026-06-23")
    print()

    game = get_phillies_nationals_game()

    if game is None:
        print("No Phillies vs Nationals game found on 2026-06-23.")
        return

    away = game["teams"]["away"]
    home = game["teams"]["home"]

    away_name = away["team"]["name"]
    home_name = home["team"]["name"]

    is_home = home["team"]["id"] == PHILLIES_ID

    phillies_data = home if is_home else away
    nationals_data = away if is_home else home

    phillies_wins = phillies_data["leagueRecord"]["wins"]
    phillies_losses = phillies_data["leagueRecord"]["losses"]
    nationals_wins = nationals_data["leagueRecord"]["wins"]
    nationals_losses = nationals_data["leagueRecord"]["losses"]

    phillies_record_pct = phillies_wins / (phillies_wins + phillies_losses)
    nationals_record_pct = nationals_wins / (nationals_wins + nationals_losses)

    phillies_pitcher = phillies_data.get("probablePitcher", {})
    nationals_pitcher = nationals_data.get("probablePitcher", {})

    phillies_pitcher_name = phillies_pitcher.get("fullName", "TBD")
    nationals_pitcher_name = nationals_pitcher.get("fullName", "TBD")

    phillies_pitcher_stats = get_pitcher_stats(phillies_pitcher.get("id"))
    nationals_pitcher_stats = get_pitcher_stats(nationals_pitcher.get("id"))

    last_10_start = TARGET_DATE - timedelta(days=14)

    phillies_ops_last_10 = get_team_hitting_ops(
        PHILLIES_ID,
        last_10_start.isoformat(),
        TARGET_DATE.isoformat()
    )

    nationals_ops_last_10 = get_team_hitting_ops(
        NATIONALS_ID,
        last_10_start.isoformat(),
        TARGET_DATE.isoformat()
    )

    phillies_top5_ops_last5, phillies_top5 = get_top_5_hitter_heat(PHILLIES_ID)
    nationals_top5_ops_last5, nationals_top5 = get_top_5_hitter_heat(NATIONALS_ID)

    win_probability, factors = estimate_win_probability(
        phillies_record_pct,
        nationals_record_pct,
        phillies_pitcher_stats,
        nationals_pitcher_stats,
        phillies_ops_last_10,
        nationals_ops_last_10,
        phillies_top5_ops_last5,
        nationals_top5_ops_last5,
        is_home
    )

    print(f"Game: {away_name} at {home_name}")
    print(f"Game Time: {game['gameDate']}")
    print(f"Location: {'Home' if is_home else 'Away'}")
    print()

    print("Starting Pitchers:")
    print(
        f"Phillies: {phillies_pitcher_name} | "
        f"ERA: {phillies_pitcher_stats['era'] or 'TBD'} | "
        f"WHIP: {phillies_pitcher_stats['whip'] or 'TBD'}"
    )
    print(
        f"Nationals: {nationals_pitcher_name} | "
        f"ERA: {nationals_pitcher_stats['era'] or 'TBD'} | "
        f"WHIP: {nationals_pitcher_stats['whip'] or 'TBD'}"
    )
    print()

    print("Team Records:")
    print(f"Phillies: {phillies_wins}-{phillies_losses} ({phillies_record_pct:.3f})")
    print(f"Nationals: {nationals_wins}-{nationals_losses} ({nationals_record_pct:.3f})")
    print()

    print("Recent Team Offense:")
    print(f"Phillies OPS last ~10 games: {phillies_ops_last_10 or 'TBD'}")
    print(f"Nationals OPS last ~10 games: {nationals_ops_last_10 or 'TBD'}")
    print()

    print("Top 5 Hitter Heat:")
    print(f"Phillies top 5 OPS last ~5 games: {phillies_top5_ops_last5 or 'TBD'}")
    print("Phillies top 5 by season OPS:")
    for player in phillies_top5:
        print(f"- {player['name']}: {player['season_ops']}")

    print()

    print(f"Nationals top 5 OPS last ~5 games: {nationals_top5_ops_last5 or 'TBD'}")
    print("Nationals top 5 by season OPS:")
    for player in nationals_top5:
        print(f"- {player['name']}: {player['season_ops']}")

    print()

    print(f"Phillies Win Probability: {win_probability * 100:.1f}%")
    print()

    print("Why:")
    for name, adjustment in factors:
        print_factor_line(name, adjustment)


if __name__ == "__main__":
    main()