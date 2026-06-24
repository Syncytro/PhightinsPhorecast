print("🌦️ PHIGHTINS' PHORECAST 🌦️")
print()

wins_last_10 = 7

if wins_last_10 >= 7:
    forecast = "Sunny with a chance of Schwarbombs"
elif wins_last_10 >= 5:
    forecast = "Partly Cloudy"
else:
    forecast = "Storm Warning"

print("Today's Forecast:")
print(forecast)