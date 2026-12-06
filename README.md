# Älvsjö departure board (Raspberry Pi)

A full-screen departure board for **pendeltåg northbound from Älvsjö**
(Märsta, Uppsala, Bålsta, Kungsängen), using realtime data from Trafiklab's
**SL APIs**, plus the weather from **Open-Meteo**. None of them need a key or sign-up.

The page is laid out for an **800×480** screen; on other screens it scales to fit.

- `server.py` fetches departures every 20 s at most, keeps only northbound pendeltåg
  (`direction_code 2`), and serves the page on `http://localhost:8080`. It uses only
  Python's standard library.
- `static/index.html` is the board: a clock, the next 3 trains you can still make (trains leaving within 5 minutes are hidden; change `MIN_LEAD_MS` / `MAX_ROWS` at the top of the script) with line, destination,
  platform (spår) and a countdown, delays ("ord. 19:12"), cancellations (Inställd) and
  SL disruptions in a yellow banner above the list (several take turns every 8 s). Only disruptions
  on your lines, either for the whole line or at a station on your route, are shown (from SL's
  Deviations API, `/api/disruptions`). Per-train notes get a warning line and a coloured edge.
  If the train data goes stale, the footer turns red.
- **Trip screens (swipe left/right, or tap to go to the next):** the same departures, each with the
  arrival time if you take that train, the change and total travel time:
  - **Alviks strand**, e.g. `Byte Årstaberg · Spårvagn 30 20:26`
  - **Universitetet**, e.g. `Byte T-Centralen · Tunnelbana 14 20:35`
  They use SL's journey planner (`/api/trips/0`, `/api/trips/1`, refreshed every minute).
  The header shows where the screen goes, e.g. `→ Alviks strand`.
- **Weather:** the current temperature and an icon sit next to the clock on every screen. The last
  screen is today's weather: now, max/min, wind, rain and sunrise/sunset, and every second hour
  ahead (with the chance of rain when it's 10% or more). From Open-Meteo (`/api/weather`, every 10 min).
  The server tries HTTPS first and falls back to HTTP, because older Pi systems don't trust its certificate.
- The screen you were on is remembered across reloads.
- **Night mode, 23:00–05:00:** only the weather screen is shown (no swiping) and no train data is
  fetched. At 05:00 the board goes back to the screen it showed before, with fresh data.
  Change the hours with `QUIET_FROM` / `QUIET_TO` at the top of the script in `static/index.html`.
- `install.sh` sets it up as a service and opens it full screen in Chromium at boot.

## Install on the Pi

You need Raspberry Pi OS **with desktop** (Bookworm or newer) and a network connection.

1. Copy the folder to the Pi, for example from Windows:
   ```
   scp -r alvsjo-board pi@raspberrypi.local:~/
   ```
2. On the Pi:
   ```
   cd ~/alvsjo-board
   chmod +x install.sh
   ./install.sh
   sudo reboot
   ```

After the reboot, the Pi logs in on its own and shows the board full screen.

## Useful commands

| What | Command |
|---|---|
| Server status | `systemctl status alvsjo-board` |
| Server logs | `journalctl -u alvsjo-board -f` |
| Raw data | `curl localhost:8080/api/departures` (or `/api/weather`) |
| Leave the kiosk | `Alt+F4` (or `pkill chromium`) |
| Stop starting at boot | `rm ~/.config/autostart/alvsjo-board.desktop` |

## Changing station or direction

Edit the `Environment=` lines in `/etc/systemd/system/alvsjo-board.service`, then run
`sudo systemctl daemon-reload && sudo systemctl restart alvsjo-board`.

- `DIRECTION_CODE=1` shows southbound trains (Södertälje, Nynäshamn) instead.
  If you change it, also edit the subtitle text in `static/index.html`.
- Trip screens come from `TRIP_DESTS`, as `id=Name` pairs separated by `;`, one screen each. Default:
  `Environment="TRIP_DESTS=9091001000009812=Alviks strand;9091001000009203=Universitetet"`
  Find ids with
  `https://journeyplanner.integration.sl.se/v2/stop-finder?name_sf=Universitetet&type_sf=any&any_obj_filter_sf=2`.
- The weather location is `LAT` / `LON` (default Älvsjö: `59.278` / `18.010`).
- To find another station's `SITE_ID`, look it up in
  `https://transport.integration.sl.se/v1/sites?expand=false`.
