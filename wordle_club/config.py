import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    token: str
    guild_id: int
    channel_id: int
    wordle_app_id: int
    database: str

    @classmethod
    def from_env(cls):
        load_dotenv()
        token = os.environ.get("DISCORD_TOKEN", "").strip()
        if not token:
            raise ValueError("Set DISCORD_TOKEN in .env")
        ids = {}
        for key in ("DISCORD_GUILD_ID", "WORDLE_CHANNEL_ID", "WORDLE_APP_ID"):
            value = os.environ.get(key, "")
            if not value.isdecimal() or int(value) <= 0:
                raise ValueError(f"Set {key} to a positive Discord ID")
            ids[key] = int(value)
        return cls(
            token,
            ids["DISCORD_GUILD_ID"],
            ids["WORDLE_CHANNEL_ID"],
            ids["WORDLE_APP_ID"],
            os.environ.get("DATABASE_PATH", "data/wordle.sqlite3"),
        )
