# Weather tool for B.O.B. (short design)

Approved in conversation 2026-12-16 ("Yes, add weather"), after the web-search live test.

- **Why:** web search took 13 s for the weather and found a week-old forecast. Open-Meteo is free, needs no key or sign-in, answers in about a second, and gives a current forecast.
- **Approaches:**
  - Open-Meteo tool: chosen.
  - Keep using web search: rejected. It is slow and was stale.
  - A keyed weather API (OpenWeatherMap and the like): rejected. It needs a key to keep and gives no gain here.
- **The tool:** a seventh `bob` tool, `weather(place?)`.
  - It looks the place up with Open-Meteo's geocoding API. "City, State" prefers a result whose region or country matches.
  - It returns current conditions plus 7 daily lines: conditions in words, high and low in °F, precipitation chance, and wind in mph.
  - Plain `urllib`, so no new dependency. Timeout 5 s.
- **Home place:** used when the user doesn't name one. It is set with `VA_HOME_PLACE`, kept out of the repo in `~/.config/bob/env`, which `scripts/bob.sh` loads. With none set and no place named, the tool says to ask the user where.
- **Prompt:** use `weather` for any weather or forecast question, never web search.
- **Guest mode:** the tool stays on (it isn't personal).
- **Safety:**
  - Only Open-Meteo is contacted, and only with a place name, capped at 80 characters.
  - Results are numbers and Open-Meteo's own place names, wrapped as untrusted like the other outside text.
  - Errors are spoken as "I couldn't get the weather right now.", never a traceback.
  - The connector lockdown is unchanged; the allowed list grows to seven `bob` tools plus WebSearch.
