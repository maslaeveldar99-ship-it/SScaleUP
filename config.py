import os
from pathlib import Path
from dotenv import load_dotenv

# ROOT = папка бота. База общая для всех ботов и лежит рядом с папками ботов: ../data
ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT.parent / '.env')
load_dotenv(ROOT / '.env', override=True)
load_dotenv(ROOT / 'settings.env', override=True)


def _ids(s):
    return {int(x) for x in s.replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()}


ADMIN_IDS = _ids(os.getenv("ADMIN_IDS", ""))
CONTROL_TOKEN = os.getenv("CONTROL_TOKEN", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "claude-sonnet-5-5")
AI_DAILY_LIMIT = int(os.getenv("AI_DAILY_LIMIT", "100"))
DB_PATH = os.getenv("DB_PATH", str(ROOT.parent / "data" / "scaleup.db"))
MEDIA_DIR = os.getenv("MEDIA_DIR", str(ROOT.parent / "data" / "media"))
DAILY_HOUR = int(os.getenv("DAILY_HOUR", "9"))
TZ_NAME = os.getenv("TZ_NAME", "UTC")
