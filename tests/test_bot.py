import asyncio
import datetime as dt
import sys
from pathlib import Path
from types import SimpleNamespace

import discord
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))
import bot
import render

DAY = dt.date(2027, 1, 5)


def test_captions():
    assert render.caption(dt.date(2026, 12, 16)) == (
        "Today's December 16th, so we have a week plus a day until the 24th."
    )
    names = [render.ordinal(d) for d in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 30, 31)]
    assert names == "1st 2nd 3rd 4th 11th 12th 13th 21st 22nd 23rd 30th 31st".split()


@pytest.mark.parametrize(
    "day, left",
    [
        ((2026, 12, 30), "51 weeks plus 2 days"),
        ((2026, 12, 31), "51 weeks plus 1 day"),
        ((2026, 12, 15), "1 week plus 2 days"),
        ((2026, 12, 16), "a week plus a day"),
        ((2026, 12, 17), "1 week plus 0 days"),
        ((2026, 12, 23), "0 weeks plus 1 day"),
        ((2026, 12, 24), "0 weeks and 0 days"),
        ((2026, 12, 25), "0 weeks and 0 days"),
        ((2026, 12, 26), "51 weeks plus 6 days"),
        ((2027, 12, 26), "52 weeks plus 0 days"),  # 2028 is a leap year
    ],
)
def test_countdown(day, left):
    assert f"so we have {left} until the 24th." in render.caption(dt.date(*day))


def test_every_caption_fits_the_frame():
    for offset in range(366):
        text = render.caption(dt.date(2028, 1, 1) + dt.timedelta(offset))
        left, top, right, bottom = render.draw_caption(text).getbbox()
        assert left >= 4 and right <= render.WIDTH - 4
        assert top >= 310 and bottom <= render.HEIGHT


@pytest.mark.skipif(not render.CLEAN.exists(), reason="run tools/prepare_assets.py")
@pytest.mark.parametrize("day", [dt.date(2026, 12, 16), dt.date(2026, 9, 30)])
def test_gif_loops_and_fits_the_upload_limit(tmp_path, day):
    gif = render.render(day, tmp_path / "x.gif")
    assert gif.stat().st_size < 10_000_000
    with Image.open(gif) as image:
        assert image.size == (640, 358)
        assert image.n_frames == 57 and image.info["loop"] == 0


@pytest.mark.parametrize(
    "after, hours",
    [
        (dt.datetime(2027, 1, 5), 24),
        (dt.datetime(2027, 3, 14), 23),  # clocks go forward
        (dt.datetime(2027, 11, 7), 25),  # clocks go back
        (dt.datetime(2026, 12, 31), 24),
    ],
)
def test_next_midnight(after, hours):
    start = after.replace(tzinfo=bot.TIMEZONE)
    end = bot.next_midnight(start)
    assert end.time() == dt.time() and end.date() == start.date() + dt.timedelta(1)
    assert end.timestamp() - start.timestamp() == hours * 3600


def test_store():
    store = bot.Store(":memory:")
    store.set_channel(1, 10, DAY)
    assert store.due(DAY) == []  # first post waits for midnight
    tomorrow = DAY + dt.timedelta(1)
    assert store.due(tomorrow) == [(1, 10)]
    store.mark_posted(1, tomorrow)
    store.set_channel(1, 11, tomorrow)  # moving channel does not repost
    assert store.due(tomorrow) == [] and store.channel(1) == 11
    store.remove(1)
    assert store.channel(1) is None


def http_error(kind, status):
    return kind(SimpleNamespace(status=status, reason="x"), "x")


def test_post_due_retries_only_temporary_failures(tmp_path):
    sent = []
    failures = {
        20: http_error(discord.Forbidden, 403),
        30: http_error(discord.DiscordServerError, 503),
    }

    def messageable(channel_id):
        async def send(file):
            if channel_id in failures:
                raise failures[channel_id]
            sent.append((channel_id, file.filename, file.description))

        return SimpleNamespace(send=send)

    async def run():
        store = bot.Store(":memory:")
        for guild in (1, 2, 3):
            store.set_channel(guild, guild * 10, DAY - dt.timedelta(1))
        client = bot.Countdown(store, tmp_path)
        client.get_partial_messageable = messageable
        (tmp_path / f"{DAY}.gif").write_bytes(b"GIF89a")

        assert not await client.post_due(DAY)
        assert sent == [(10, "today.gif", render.caption(DAY))]
        assert store.due(DAY) == [(3, 30)]
        failures.clear()
        assert await client.post_due(DAY)
        assert [s[0] for s in sent] == [10, 30]

    asyncio.run(run())


def test_modal_payload():
    async def run():
        modal = bot.SetupModal(None, 123)
        label = modal.to_dict()["components"][0]
        assert label["type"] == 18  # label
        select = label["component"]
        assert select["type"] == 8  # channel select
        assert select["required"] is False and select["min_values"] == 0
        assert select["default_values"] == [{"id": 123, "type": "channel"}]
        bot.SetupModal(None, None).to_dict()

    asyncio.run(run())
