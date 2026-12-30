"""Posts a daily GIF whose caption shows today's date."""

import asyncio
import datetime as dt
import logging
import os
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

import discord
from discord import app_commands

import render

log = logging.getLogger("countdown")

TIMEZONE = ZoneInfo(os.environ.get("TIMEZONE", "America/Chicago"))
DATA_DIR = Path(os.environ.get("STATE_DIRECTORY", "data"))
RENDER_AHEAD = dt.timedelta(minutes=5)
RETRY_DELAY = dt.timedelta(minutes=5)
CONCURRENT_POSTS = 5


def now() -> dt.datetime:
    return dt.datetime.now(TIMEZONE)


def seconds_until(moment: dt.datetime) -> float:
    # Subtract in UTC: same-zone subtraction ignores daylight saving changes.
    return (moment.astimezone(dt.UTC) - dt.datetime.now(dt.UTC)).total_seconds()


def next_midnight(after: dt.datetime) -> dt.datetime:
    tomorrow = after.date() + dt.timedelta(days=1)
    return dt.datetime.combine(tomorrow, dt.time(), TIMEZONE)


class Store:
    """The chosen channel per server, and the last date posted there."""

    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS channels ("
            "guild_id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, "
            "last_posted TEXT NOT NULL)"
        )

    def channel(self, guild_id: int) -> int | None:
        row = self.db.execute(
            "SELECT channel_id FROM channels WHERE guild_id = ?", (guild_id,)
        ).fetchone()
        return row and row[0]

    def set_channel(self, guild_id: int, channel_id: int, today: dt.date) -> None:
        # A new server counts as posted today, so its first post is at midnight.
        self.db.execute(
            "INSERT INTO channels VALUES (?, ?, ?) "
            "ON CONFLICT (guild_id) DO UPDATE SET channel_id = excluded.channel_id",
            (guild_id, channel_id, today.isoformat()),
        )

    def remove(self, guild_id: int) -> None:
        self.db.execute("DELETE FROM channels WHERE guild_id = ?", (guild_id,))

    def guild_ids(self) -> list[int]:
        return [row[0] for row in self.db.execute("SELECT guild_id FROM channels")]

    def due(self, today: dt.date) -> list[tuple[int, int]]:
        return self.db.execute(
            "SELECT guild_id, channel_id FROM channels WHERE last_posted < ?",
            (today.isoformat(),),
        ).fetchall()

    def mark_posted(self, guild_id: int, today: dt.date) -> None:
        self.db.execute(
            "UPDATE channels SET last_posted = ? WHERE guild_id = ?",
            (today.isoformat(), guild_id),
        )


class SetupModal(discord.ui.Modal, title="Daily GIF setup"):
    def __init__(self, bot: "Countdown", current: int | None):
        super().__init__()
        self.bot = bot
        self.channel = discord.ui.Label(
            text="Channel",
            description="Posts daily at midnight Central. Leave empty to turn it off.",
            component=discord.ui.ChannelSelect(
                channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                required=False,
                min_values=0,
                max_values=1,
                default_values=[discord.Object(current)] if current else [],
            ),
        )
        self.add_item(self.channel)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        chosen = self.channel.component.values
        if not chosen:
            self.bot.store.remove(guild_id)
            await interaction.response.send_message(
                "Daily posts are off. Run `/setup` to turn them back on.", ephemeral=True
            )
            return

        channel = chosen[0]
        missing = missing_permissions(interaction.guild, channel.id)
        if missing:
            await interaction.response.send_message(
                f"Nothing changed. I need these permissions in {channel.mention} first: "
                f"**{', '.join(missing)}**.",
                ephemeral=True,
            )
            return

        self.bot.store.set_channel(guild_id, channel.id, now().date())
        midnight = int(next_midnight(now()).timestamp())
        await interaction.response.send_message(
            f"I'll post in {channel.mention} every day at midnight Central. "
            f"Next post: <t:{midnight}:R>.",
            ephemeral=True,
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error("Setup failed", exc_info=error)
        if not interaction.response.is_done():
            await interaction.response.send_message(
                "Something went wrong. Please try again.", ephemeral=True
            )


def missing_permissions(guild: discord.Guild, channel_id: int) -> list[str]:
    channel = guild.get_channel(channel_id)
    if channel is None:  # not sent to bots that cannot see it
        return ["View Channel"]
    have = channel.permissions_for(guild.me)
    needed = {
        "View Channel": have.view_channel,
        "Send Messages": have.send_messages,
        "Attach Files": have.attach_files,
    }
    return [name for name, granted in needed.items() if not granted]


class Countdown(discord.Client):
    def __init__(self, store: Store, gif_dir: Path):
        super().__init__(
            intents=discord.Intents(guilds=True),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.store = store
        self.gif_dir = gif_dir
        self.render_lock = asyncio.Lock()
        self.tree = app_commands.CommandTree(self)
        self.tree.add_command(setup)

    async def setup_hook(self) -> None:
        await self.tree.sync()
        self.scheduler = asyncio.create_task(self.run_schedule())

    async def on_ready(self) -> None:
        log.info("Ready as %s in %d servers", self.user, len(self.guilds))
        joined = {guild.id for guild in self.guilds}
        for guild_id in self.store.guild_ids():
            if guild_id not in joined:  # removed while the bot was offline
                self.store.remove(guild_id)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self.store.remove(guild.id)

    async def gif_for(self, date: dt.date) -> Path:
        path = self.gif_dir / f"{date}.gif"
        async with self.render_lock:
            if not path.exists():
                await asyncio.to_thread(render.render, date, path)
                for old in self.gif_dir.glob("*.gif"):
                    if old.stem < now().date().isoformat():
                        old.unlink()
        return path

    async def run_schedule(self) -> None:
        """Post whatever is due now, then wait for the next midnight. Repeat."""
        await self.wait_until_ready()
        while True:
            try:
                today = now().date()
                finished = await self.post_due(today)
                midnight = next_midnight(now())
                if not finished:
                    retry = now() + RETRY_DELAY
                    await asyncio.sleep(max(0, seconds_until(min(retry, midnight))))
                    continue
                await asyncio.sleep(max(0, seconds_until(midnight - RENDER_AHEAD)))
                await self.gif_for(midnight.date())
                while (wait := seconds_until(midnight)) > 0:
                    await asyncio.sleep(wait)
            except Exception:
                log.exception("Schedule error, retrying")
                await asyncio.sleep(RETRY_DELAY.total_seconds())

    async def post_due(self, today: dt.date) -> bool:
        """Post to every server still due today. False if any need a retry."""
        due = self.store.due(today)
        if not due:
            return True
        gif = await self.gif_for(today)
        limit = asyncio.Semaphore(CONCURRENT_POSTS)

        async def post(guild_id: int, channel_id: int) -> bool:
            async with limit:
                try:
                    await self.get_partial_messageable(channel_id).send(
                        file=discord.File(
                            gif, filename="today.gif", description=render.caption(today)
                        )
                    )
                except (discord.Forbidden, discord.NotFound) as error:
                    # An admin has to fix this, so try again tomorrow.
                    log.warning("Cannot post in server %d: %s", guild_id, error)
                except Exception:
                    log.exception("Post failed in server %d", guild_id)
                    return False
                self.store.mark_posted(guild_id, today)
                return True

        results = await asyncio.gather(*(post(*row) for row in due))
        log.info("Posted %s to %d of %d servers", today, sum(results), len(due))
        return all(results)


@app_commands.command(description="Choose the channel for the daily GIF, or turn it off")
@app_commands.guild_only()
@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def setup(interaction: discord.Interaction) -> None:
    bot: Countdown = interaction.client
    current = bot.store.channel(interaction.guild_id)
    if current and interaction.guild.get_channel(current) is None:
        current = None
    await interaction.response.send_modal(SetupModal(bot, current))


@setup.error
async def setup_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message(
            "Only administrators can do that.", ephemeral=True
        )
    else:
        log.error("/setup failed", exc_info=error)


def main() -> None:
    discord.utils.setup_logging()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    bot = Countdown(Store(DATA_DIR / "countdown.db"), DATA_DIR / "gifs")
    bot.run(os.environ["DISCORD_TOKEN"], log_handler=None)


if __name__ == "__main__":
    main()
