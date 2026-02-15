# Crypto Trading Bot Configuration
# Copy this file to config.py and fill in your credentials

# Telegram Bot Token
# Get it from @BotFather on Telegram
TELEGRAM_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN_HERE"

# Binance API Credentials (Optional for public data)
# Get from https://www.binance.com/en/my/settings/api-management
BINANCE_API_KEY = "YOUR_BINANCE_API_KEY_HERE"
BINANCE_API_SECRET = "YOUR_BINANCE_API_SECRET_HERE"

# Database Settings
DATABASE_NAME = "crypto_bot.db"

# Alert Monitor Settings
ALERT_CHECK_INTERVAL = 30  # seconds

# Chart Settings
CHART_DEFAULT_TIMEFRAME = "1h"
CHART_DEFAULT_LIMIT = 100

# Price Update Settings
PRICE_CACHE_DURATION = 5  # seconds
