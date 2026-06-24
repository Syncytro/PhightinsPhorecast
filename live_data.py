import requests

PHILLIES_ID = 143

url = f"https://statsapi.mlb.com/api/v1/teams/{PHILLIES_ID}"

response = requests.get(url)

data = response.json()

team_name = data["teams"][0]["name"]

print("🌦️ PHIGHTINS' PHORECAST 🌦️")
print()
print("Connected Successfully")
print(f"Tracking: {team_name}")
print()
print("Today's Forecast:")
print("Sunny with a chance of Schwarbombs")