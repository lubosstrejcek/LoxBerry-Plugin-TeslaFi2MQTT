# TeslaFi2MQTT – LoxBerry plugin

Publishes your Tesla's state from [TeslaFi](https://www.teslafi.com) to MQTT, so the LoxBerry MQTT Gateway can pass it to the Loxone Miniserver.

- **Read-only.** Uses the data TeslaFi already logged – it never wakes the car and sends no commands.
- **No Bluetooth, no Tesla developer account.** Only a TeslaFi token.
- **Two ways to connect:** TeslaFi MCP token (read-only, Bearer) or the classic TeslaFi API token (`feed.php?command=lastGood`). Mode *auto* tries MCP first.
- Pure Python standard library (no pip packages), runs as a systemd service as user `loxberry`.
- Config changes from the web page apply within seconds, no restart needed.

## Typical use

Tell which car is charging on a Loxone Wallbox: `teslafi/charging_at_home = 1` while your Tesla is charging at home. Combine it with the Wallbox block (e.g. feed a user ID into input `Uid`) to log every charging session per car.

## MQTT topics (retained, base topic `teslafi`)

| Topic | Value |
|---|---|
| `teslafi/charging` | 1 = charging (Charging/Starting) |
| `teslafi/charging_at_home` | 1 = charging and at a home location |
| `teslafi/plugged_in_at_home` | 1 = cable connected and at a home location |
| `teslafi/plugged_in` | 1 = cable connected |
| `teslafi/charging_state` | text from Tesla (Disconnected, Charging, Complete, Stopped, …) |
| `teslafi/charger_power_kw` | current charging power |
| `teslafi/energy_added_kwh` | energy added in the current/last session |
| `teslafi/battery_level_pct`, `charge_limit_pct`, `range_km`, `time_to_full_h` | battery |
| `teslafi/location`, `teslafi/at_home` | TeslaFi tagged location; 1 if it matches *Home location name(s)* |
| `teslafi/car_state`, `vehicle_name`, `odometer_km`, `locked`, `sentry_mode`, `inside_temp`, `outside_temp`, `firmware` | vehicle |
| `teslafi/last_updated`, `last_updated_epoch` | time of the TeslaFi record |
| `teslafi/status/ok`, `status/error`, `status/source`, `status/lastpoll` | plugin health |
| `teslafi/status/alert` | 1 = TeslaFi could not be read for 30 minutes in a row (for a notification in Loxone) |

The plugin registers the subscription `teslafi/#` with the MQTT Gateway. In Loxone Config create *Virtual HTTP inputs* / use the MQTT Gateway incoming overview to see the generated names (e.g. `teslafi_charging_at_home`).

## Setup

1. Install the plugin ZIP in LoxBerry (System → Plugin Management).
2. Open the plugin page, paste your TeslaFi token (MCP token from teslafi.com → MCP, or the API token from TeslaFi Settings → API), set your home location name as tagged in TeslaFi (default `Home`), save.
3. Status and published values are shown on the same page.

## Support

If the plugin saves you time, you can support its development with a coffee: [buymeacoffee.com/lubosstrejcek](https://buymeacoffee.com/lubosstrejcek).

## License

MIT – see [LICENSE](LICENSE).
