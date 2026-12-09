# Garmin setup

Zatopek talks to Garmin in two ways. Both keep their credentials outside this repo.

## Reading data: Garmin's official Personal API
- Create a key at https://connect.garmin.com/app/settings/personalApiToken. Keys expire
  (you choose 30 days to 1 year), so set a reminder to renew it.
- Save it to `~/.config/garmin/connect-personal-api-key`, or set `GARMIN_PERSONAL_API_KEY`.
- Test it: `gc-personal --quiet activities --limit 3`
- It is read-only. It covers activities (with FIT download), sleep, HRV, body battery, stress,
  heart rate, heart rate zones, VO2 max, daily summaries, weight and SpO2.
- Docs: https://developer.garmin.com/gc-developer-program/personal/personal-api/

## Pushing workouts: the unofficial `garminconnect` library
- The Personal API can't create or schedule workouts, so `zatopek push` uses the community
  `garminconnect` library. It is not supported by Garmin and can break when Garmin changes
  their login. If that happens, only pushing workouts is lost; reading data still works.
- Log in once: `zatopek login` (email, password, MFA code). Tokens are saved to
  `~/.garminconnect`. Your password is not stored.
- Logging in from a VPN or a cloud server is often blocked. Log in from a home connection.
- To use the tokens somewhere else (a server), set `GARMINTOKENS` to a token folder path, or to
  the contents of `~/.garminconnect/garmin_tokens.json`. Treat that file like a password.

## If a push fails with a 401
Turn off any VPN and retry. If it still fails, run `zatopek login` again.
