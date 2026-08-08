import os
from datetime import UTC

from dotenv import load_dotenv

load_dotenv()

BINANCE_API_KEY = os.getenv("BINANCE_API_KEY")
BINANCE_API_SECRET = os.getenv("BINANCE_API_SECRET")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

SYMBOL = "BTCUSDT"

TIMEFRAME = "1m"

CHECK_INTERVAL = 1

BASIS_POINT = 0.0001

fvg5_min_bp: float = 0.15
fvg1_min_bp: float = 0.15
proximity_bp: float = 5.0

usd_per_pt: float = 2
rr_stop_pts: float = 15.0
rr_target_pts: float = 45.0
rr_partial_pts: float = 15.0
rr_ext_pts: float = 60.0

# all will break if changed
tz = UTC
