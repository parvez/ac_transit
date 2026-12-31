# AC Transit for Home Assistant

**Alameda County's AC Transit buses, live on your wall. Stop checking your phone and know when to leave.**

See your next 5 buses, the 2 you just missed, and where they are on a live map.

[![Tests](https://img.shields.io/github/actions/workflow/status/parvez/ac_transit/tests.yaml?branch=main&label=tests)](https://github.com/parvez/ac_transit/actions/workflows/tests.yaml)
[![Home Assistant 2025.10 or later](https://img.shields.io/badge/Home%20Assistant-2025.10%2B-blue)](#what-you-need)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/overview-light.png">
  <img alt="A dashboard with a map of live buses, the next bus at each stop, and a stop with its previous and next buses." src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/overview.png">
</picture>

*All pictures here use an invented route, and the map background is an illustration. Yours shows real streets.*

Made for people who ride **AC Transit** in Alameda County, in places like Oakland, Berkeley, Alameda, Hayward and Fremont. It works for AC Transit stops in Contra Costa County too, such as Richmond. Other agencies, such as BART and Wheels, aren't included.

## Why you'll like it

- **Your bus at a glance.** Put it on a kitchen tablet or a screen by the door. Everyone at home can see it.
- **Your home tells you when to go.** Get a message, flash a light or play an announcement before the bus comes.
- **Did I just miss it?** See the previous 2 buses and when they left, so you know if yours is gone or just late.
- **Watch it come.** Live buses on your routes move across the map to your stop.
- **Honest times.** Each bus says if it's live, late, early, canceled or only from the timetable.
- **Works when live times don't.** The timetable takes over, with holidays included when AC Transit publishes them.
- **Ready-made cards.** They find your stops by themselves and follow your light or dark theme.
- **Private.** It talks only to AC Transit. No ads, no tracking.

## Why not just use the app?

[AC Transit's own app](https://www.actransit.org/app) is good when you're out. At home, this is better:

| | A phone app | This, in Home Assistant |
| --- | --- | --- |
| **Checking the bus** | Pick up your phone and open the app | Look at the screen on your wall |
| **Who can see it** | Whoever has the phone | Everyone at home |
| **Time to leave** | A notification on your phone | Phone messages, lights, speakers, or anything else in Home Assistant |
| **Your dashboard** | Buses only | Buses next to your weather, calendar and lights |

Keep the app for planning trips, paying fares and riding around town. This doesn't do those.

This is an unofficial project. It isn't made, supported or endorsed by AC Transit.

## What you need

- Home Assistant 2025.10 or later. The integration's icon needs 2026.3 or later.
- A free API token from AC Transit. Step 1 shows how to get one.
- Your stop's street, or the 5-digit number on its sign.

## Set it up

### 1. Get your free token

1. Open [AC Transit's registration page](https://api.actransit.org/transit/Account/Register).
2. Fill in your name and email. If you have no company, enter something like `Personal`.
3. Under **Reason**, say what it's for. For example:
   > Personal, non-commercial use with Home Assistant. It shows bus times and positions for my stops on a home dashboard, using the GTFS timetable, GTFS-Realtime trip updates, vehicle positions and service alerts. It makes about two requests per minute while buses are running.
4. Read AC Transit's [terms](https://www.actransit.org/data-terms-and-conditions), agree to them if you're happy with them, and register.
5. Keep the token AC Transit gives you. Treat it like a password: don't share it or post it in an issue.

If the form doesn't go through, turn off ad and privacy blockers for that page and try again.

### 2. Install the integration

[![Open this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=parvez&repository=ac_transit&category=integration)

1. In Home Assistant 2026.11 or later, go to **Settings > Marketplace** and search for **AC Transit**. In older versions, search for it in HACS. Or use the button above.
2. Download **AC Transit** and restart Home Assistant.

<details>
<summary>Without the Marketplace or HACS</summary>

Copy `custom_components/ac_transit` into the `custom_components` folder of your configuration, then restart Home Assistant.

</details>

### 3. Enter your token

Go to **Settings > Devices & services > Add integration**, search for **AC Transit**, and paste your token.

<img alt="The AC Transit form with a field for the token" src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/setup-token.png" width="480">

### 4. Add your stops

On the AC Transit page, choose **Add stop** and type one of these:

- **A street or place**, such as `main oak`. A part of the name is enough, in any order.
- **The stop's number**, from the bus stop sign.
- **Nothing**, to see the stops near your home.

<img alt="The form that asks for a street, a place or the stop's number" src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/setup-stop.png" width="480">

Pick your stop from the list. Each side of the street is its own stop, so check where the buses go. If you typed a number, there's no list.

<img alt="The stops that were found, each with its number, routes and where they go" src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/setup-pick.png" width="480">

Then pick a route, or all of them. A search can take up to a minute.

<img alt="The form that asks which route to show" src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/setup-route.png" width="480">

Repeat this for every stop you use, such as the one for the way back.

### 5. Add the cards

Edit a dashboard, choose **Add card**, and search for **AC Transit**. The cards show all your stops without any setup.

## The cards

### Map

<picture>
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/map-light.png">
  <img alt="A map with live buses and stops, and the next bus at each stop below it" src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/map.png">
</picture>

A blue bus is on its way to your stop, and a gray one has passed it. The arrow is the direction it's going. Tap a bus for its details. A bus appears when its trip starts.

### Stop

<picture>
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/stop-light.png">
  <img alt="Two buses that left, five next buses, a canceled bus and a service alert" src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/stop.png">
</picture>

The previous 2 and next 5 buses, with service alerts. A green dot means the time is live.

### Next bus

<picture>
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/next-light.png">
  <img alt="One line per stop with the minutes until the next bus" src="https://raw.githubusercontent.com/parvez/ac_transit/main/docs/images/next.png">
</picture>

One line per stop, for a small space.

### A ready-made page

To get a page like the picture at the top, add a view to a dashboard, choose **Edit in YAML**, and paste this:

```yaml
type: sections
title: Buses
icon: mdi:bus
path: buses
max_columns: 2
sections:
  - type: grid
    cards:
      - type: custom:ac-transit-map-card
        grid_options:
          columns: full
  - type: grid
    cards:
      - type: custom:ac-transit-card
        grid_options:
          columns: full
```

### Options

Every option is optional:

| Option | Card | What it does | Default |
| --- | --- | --- | --- |
| `entity` | All | Shows one stop. The map still has every bus you follow. | All stops |
| `title` | Stop | Replaces the heading, when `entity` is set | |
| `show_previous` | Stop | Shows the previous buses | `true` |
| `show_alerts` | Stop | Shows service alerts | `true` |
| `show_next` | Map | Shows the next bus at each stop | `true` |
| `height` | Map | Height of the map in pixels | `340` |

To use Home Assistant's own map card instead, add `ac_transit` to its `geo_location_sources`.

## The sensor

Each stop has a **Next bus** sensor with the time the next bus leaves. Canceled buses are skipped. Its attributes have the rest:

| Attribute | Contents |
| --- | --- |
| `upcoming` | The next 5 buses. Canceled ones are listed as well, on top of the 5. |
| `previous` | The last 2 buses that left |
| `alerts` | Current service alerts for the stop, its routes, or all of AC Transit |
| `live_times` | `on`, `idle` (no bus due for a while) or `unavailable` |

Each bus has `route`, `destination`, `time`, `scheduled` and `status`: `live`, `scheduled` or `canceled`.

For example, to get a message 10 minutes before a bus:

```yaml
triggers:
  - trigger: template
    value_template: >
      {% set bus = states('sensor.YOUR_STOP_next_bus') | as_datetime %}
      {{ bus is not none and bus - now() < timedelta(minutes=10) }}
actions:
  - action: notify.notify
    data:
      message: Time to go, the bus leaves in 10 minutes.
```

## Good to know

- Live times and bus positions are each read once a minute, and only when a bus is due within 2 hours or was due in the last hour. Alerts are read every 10 minutes. The timetable is downloaded about twice a day.
- A previous bus marked **scheduled** is only from the timetable. That happens when there was no live time for it, for example because Home Assistant was off.
- The time a bus left is its last live time, which can be a minute or so off.
- Each bus on the map is a `geo_location` entity that's there only while the bus is on its trip. Its state is the straight-line distance to your stop.

## Privacy and security

- Your token is stored in Home Assistant and sent only to AC Transit, over an encrypted connection. It isn't written to the log or the diagnostics.
- Your stops stay in Home Assistant. AC Transit sees your token and internet address, but not which stops you follow: the integration downloads the data for all buses and picks yours at home.
- Pictures of your dashboard and the diagnostics file show your stops. Think about that before you share them.
- Found a security problem? See [SECURITY.md](SECURITY.md).

## If something's wrong

| What you see | What to do |
| --- | --- |
| "AC Transit refused this token" | Check that you copied all of it. You can change it later under **AC Transit > ⋮ > Reconfigure**. |
| "No stop with this number" | Use the number on the sign, not the route's number. |
| "No stop found" | Type less, such as only the start of the street's name. Stops are named after streets and places, not cities. |
| "No bus can be boarded at this stop" | It's the end of the line. Use the stop where the bus starts its way back. |
| Everything says "scheduled" | Normal at night, and for buses that are far off. If it stays that way when a bus is close, send the diagnostics. |
| No buses on the map | A bus appears when its trip starts. |
| A card says "Configuration error" | Restart Home Assistant after installing, then refresh your browser. |

Still stuck? Choose **AC Transit > ⋮ > Download diagnostics** and open a [new issue](https://github.com/parvez/ac_transit/issues). The file leaves out your token, but it lists your stops, and issues are public.

## Data and license

The code is under the [MIT license](LICENSE).

Bus data is provided by AC Transit under its [terms](https://www.actransit.org/data-terms-and-conditions), as is and as available. AC Transit and this project don't promise that it's correct or always there, so don't rely on it when missing a bus would be serious. AC Transit's name and trademarks belong to AC Transit. They're used here only to say which buses this works with.
