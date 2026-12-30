# Haruhi Christmas Countdown

A Discord bot that posts one GIF a day, at midnight US Central time: Haruhi announcing
today's date and how long is left until December 24th. The clip's burned-in subtitle ("Today's December 16th, so we have a week
plus a day until the 24th.") is redrawn with the current date and countdown. On December 16th
the original goes out untouched.

**[Add it to your server](https://discord.com/oauth2/authorize?client_id=1587791573498724354&permissions=35840&scope=bot+applications.commands)**

## Usage

There is one command, for administrators:

- `/setup` opens a form where you pick the channel. Clear the channel to turn posts off.

The bot needs View Channel, Send Messages and Attach Files. It cannot read messages.

## Run your own

Requires Python 3.11 or newer.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python tools/prepare_assets.py   # once: downloads the clip and removes its subtitle
python render.py 2026-09-30      # optional: preview a date
DISCORD_TOKEN=... python bot.py
```

The server itself only needs `requirements.txt` and the prepared `assets/` folder.
[`deploy/haruhi-countdown.service`](deploy/haruhi-countdown.service) is a systemd unit that
expects the project in `/opt/haruhi-countdown` and the variables from
[`.env.example`](.env.example) in `/etc/haruhi-countdown/env`.

Run the tests with `pytest`.

## How it works

- `tools/prepare_assets.py` finds the subtitle, paints it out of every frame, and saves a
  clean copy of the clip.
- `render.py` draws the new subtitle in a matching font and encodes the GIF with ffmpeg.
  Each date is rendered once, a few minutes before midnight.
- `bot.py` stores each server's channel and last posted date in SQLite. If the bot is
  offline at midnight, it posts when it comes back, and never twice for the same day.

## Privacy

See [PRIVACY.md](PRIVACY.md).

## Credits

The code is under the [MIT licence](LICENSE). The font is a modified
[Arimo](https://github.com/googlefonts/arimo), under the [SIL Open Font License](assets/OFL.txt).
The clip is from *The Disappearance of Haruhi Suzumiya*, belongs to its rights holders, and is
not included in this repository. This is an unofficial fan project.
