"""
Crypto Trading Bot for Telegram
Integrated with Binance Futures via CCXT
"""

import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ParseMode
from telegram.ext import Updater, CommandHandler, CallbackQueryHandler, MessageHandler, Filters, CallbackContext
import ccxt
import requests
from datetime import datetime, timedelta
import sqlite3
import json
from typing import Dict, List, Optional
import threading
import time
import pandas as pd
import numpy as np
from io import BytesIO
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import ta

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ==================== CONFIGURATION ====================
TELEGRAM_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"  # Replace with your token
BINANCE_API_KEY = "YOUR_BINANCE_API_KEY"  # Optional for public data
BINANCE_API_SECRET = "YOUR_BINANCE_API_SECRET"  # Optional for public data

# ==================== DATABASE SETUP ====================
class Database:
    def __init__(self, db_name='crypto_bot.db'):
        self.db_name = db_name
        self.init_db()
    
    def get_connection(self):
        return sqlite3.connect(self.db_name)
    
    def init_db(self):
        conn = self.get_connection()
        cursor = conn.cursor()
        
        # Users table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Portfolio table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS portfolio (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                symbol TEXT,
                amount REAL,
                avg_price REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        ''')
        
        # Price alerts table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                symbol TEXT,
                target_price REAL,
                condition TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        ''')
        
        # Watchlist table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                symbol TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        ''')
        
        conn.commit()
        conn.close()
    
    def add_user(self, user_id, username, first_name):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT OR IGNORE INTO users (user_id, username, first_name)
            VALUES (?, ?, ?)
        ''', (user_id, username, first_name))
        conn.commit()
        conn.close()
    
    def add_portfolio(self, user_id, symbol, amount, avg_price):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO portfolio (user_id, symbol, amount, avg_price)
            VALUES (?, ?, ?, ?)
        ''', (user_id, symbol, amount, avg_price))
        conn.commit()
        conn.close()
    
    def get_portfolio(self, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT symbol, amount, avg_price FROM portfolio WHERE user_id = ?
        ''', (user_id,))
        result = cursor.fetchall()
        conn.close()
        return result
    
    def remove_portfolio(self, user_id, symbol):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            DELETE FROM portfolio WHERE user_id = ? AND symbol = ?
        ''', (user_id, symbol))
        conn.commit()
        conn.close()
    
    def add_alert(self, user_id, symbol, target_price, condition):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO alerts (user_id, symbol, target_price, condition)
            VALUES (?, ?, ?, ?)
        ''', (user_id, symbol, target_price, condition))
        conn.commit()
        conn.close()
    
    def get_alerts(self, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, symbol, target_price, condition FROM alerts 
            WHERE user_id = ? AND is_active = 1
        ''', (user_id,))
        result = cursor.fetchall()
        conn.close()
        return result
    
    def get_all_active_alerts(self):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, user_id, symbol, target_price, condition FROM alerts 
            WHERE is_active = 1
        ''')
        result = cursor.fetchall()
        conn.close()
        return result
    
    def deactivate_alert(self, alert_id):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE alerts SET is_active = 0 WHERE id = ?
        ''', (alert_id,))
        conn.commit()
        conn.close()
    
    def add_watchlist(self, user_id, symbol):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO watchlist (user_id, symbol)
            VALUES (?, ?)
        ''', (user_id, symbol))
        conn.commit()
        conn.close()
    
    def get_watchlist(self, user_id):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT symbol FROM watchlist WHERE user_id = ?
        ''', (user_id,))
        result = cursor.fetchall()
        conn.close()
        return [r[0] for r in result]
    
    def remove_watchlist(self, user_id, symbol):
        conn = self.get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            DELETE FROM watchlist WHERE user_id = ? AND symbol = ?
        ''', (user_id, symbol))
        conn.commit()
        conn.close()

# Initialize database
db = Database()

# ==================== BINANCE FUTURES INTEGRATION ====================
class BinanceFuturesAPI:
    def __init__(self, api_key=None, api_secret=None):
        self.exchange = ccxt.binance({
            'apiKey': api_key,
            'secret': api_secret,
            'enableRateLimit': True,
            'options': {
                'defaultType': 'future',
            }
        })
    
    def get_ticker(self, symbol):
        """Get current ticker data"""
        try:
            ticker = self.exchange.fetch_ticker(symbol)
            return ticker
        except Exception as e:
            logger.error(f"Error fetching ticker for {symbol}: {e}")
            return None
    
    def get_orderbook(self, symbol, limit=10):
        """Get order book"""
        try:
            orderbook = self.exchange.fetch_order_book(symbol, limit)
            return orderbook
        except Exception as e:
            logger.error(f"Error fetching orderbook for {symbol}: {e}")
            return None
    
    def get_klines(self, symbol, timeframe='1h', limit=100):
        """Get OHLCV data"""
        try:
            ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
            return df
        except Exception as e:
            logger.error(f"Error fetching klines for {symbol}: {e}")
            return None
    
    def get_funding_rate(self, symbol):
        """Get current funding rate"""
        try:
            funding = self.exchange.fetch_funding_rate(symbol)
            return funding
        except Exception as e:
            logger.error(f"Error fetching funding rate for {symbol}: {e}")
            return None
    
    def get_open_interest(self, symbol):
        """Get open interest"""
        try:
            oi = self.exchange.fetch_open_interest(symbol)
            return oi
        except Exception as e:
            logger.error(f"Error fetching open interest for {symbol}: {e}")
            return None
    
    def get_long_short_ratio(self, symbol):
        """Get long/short ratio from Binance"""
        try:
            # This requires direct API call as CCXT doesn't have built-in method
            response = requests.get(
                f'https://fapi.binance.com/futures/data/globalLongShortAccountRatio',
                params={'symbol': symbol.replace('/', ''), 'period': '5m', 'limit': 1}
            )
            data = response.json()
            if data and len(data) > 0:
                return {
                    'longShortRatio': float(data[0]['longShortRatio']),
                    'longAccount': float(data[0]['longAccount']),
                    'shortAccount': float(data[0]['shortAccount'])
                }
        except Exception as e:
            logger.error(f"Error fetching long/short ratio for {symbol}: {e}")
            return None
    
    def get_top_symbols(self, limit=20):
        """Get top symbols by volume"""
        try:
            tickers = self.exchange.fetch_tickers()
            # Filter USDT perpetual contracts
            usdt_pairs = {k: v for k, v in tickers.items() if k.endswith('/USDT')}
            # Sort by volume
            sorted_pairs = sorted(usdt_pairs.items(), key=lambda x: x[1]['quoteVolume'], reverse=True)
            return [pair[0] for pair in sorted_pairs[:limit]]
        except Exception as e:
            logger.error(f"Error fetching top symbols: {e}")
            return []
    
    def calculate_technical_indicators(self, df):
        """Calculate technical indicators"""
        try:
            # RSI
            df['rsi'] = ta.momentum.RSIIndicator(df['close'], window=14).rsi()
            
            # MACD
            macd = ta.trend.MACD(df['close'])
            df['macd'] = macd.macd()
            df['macd_signal'] = macd.macd_signal()
            df['macd_diff'] = macd.macd_diff()
            
            # Bollinger Bands
            bollinger = ta.volatility.BollingerBands(df['close'])
            df['bb_high'] = bollinger.bollinger_hband()
            df['bb_mid'] = bollinger.bollinger_mavg()
            df['bb_low'] = bollinger.bollinger_lband()
            
            # EMA
            df['ema_20'] = ta.trend.EMAIndicator(df['close'], window=20).ema_indicator()
            df['ema_50'] = ta.trend.EMAIndicator(df['close'], window=50).ema_indicator()
            
            # Volume
            df['volume_sma'] = df['volume'].rolling(window=20).mean()
            
            return df
        except Exception as e:
            logger.error(f"Error calculating indicators: {e}")
            return df

# Initialize Binance API
binance = BinanceFuturesAPI(BINANCE_API_KEY, BINANCE_API_SECRET)

# ==================== HELPER FUNCTIONS ====================
def format_number(num, decimals=2):
    """Format number with thousand separators"""
    if num >= 1_000_000_000:
        return f"${num/1_000_000_000:.2f}B"
    elif num >= 1_000_000:
        return f"${num/1_000_000:.2f}M"
    elif num >= 1_000:
        return f"${num/1_000:.2f}K"
    else:
        return f"${num:.{decimals}f}"

def format_percentage(num):
    """Format percentage"""
    emoji = "🟢" if num >= 0 else "🔴"
    return f"{emoji} {num:+.2f}%"

def create_price_chart(df, symbol):
    """Create price chart with indicators"""
    try:
        fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(12, 10), 
                                             gridspec_kw={'height_ratios': [3, 1, 1]})
        
        # Price and EMAs
        ax1.plot(df['timestamp'], df['close'], label='Price', color='#2962FF', linewidth=2)
        ax1.plot(df['timestamp'], df['ema_20'], label='EMA 20', color='#FF6D00', alpha=0.7)
        ax1.plot(df['timestamp'], df['ema_50'], label='EMA 50', color='#00C853', alpha=0.7)
        ax1.fill_between(df['timestamp'], df['bb_high'], df['bb_low'], alpha=0.1, color='gray')
        ax1.plot(df['timestamp'], df['bb_high'], '--', color='gray', alpha=0.5, linewidth=1)
        ax1.plot(df['timestamp'], df['bb_low'], '--', color='gray', alpha=0.5, linewidth=1)
        ax1.set_ylabel('Price (USDT)', fontsize=10)
        ax1.set_title(f'{symbol} - Technical Analysis', fontsize=14, fontweight='bold')
        ax1.legend(loc='upper left')
        ax1.grid(True, alpha=0.3)
        
        # Volume
        colors = ['#26A69A' if df.loc[i, 'close'] >= df.loc[i, 'open'] else '#EF5350' 
                  for i in df.index]
        ax2.bar(df['timestamp'], df['volume'], color=colors, alpha=0.6)
        ax2.plot(df['timestamp'], df['volume_sma'], color='orange', label='Vol SMA', linewidth=2)
        ax2.set_ylabel('Volume', fontsize=10)
        ax2.legend(loc='upper left')
        ax2.grid(True, alpha=0.3)
        
        # RSI
        ax3.plot(df['timestamp'], df['rsi'], color='purple', linewidth=2)
        ax3.axhline(y=70, color='r', linestyle='--', alpha=0.5)
        ax3.axhline(y=30, color='g', linestyle='--', alpha=0.5)
        ax3.fill_between(df['timestamp'], 70, 100, alpha=0.1, color='red')
        ax3.fill_between(df['timestamp'], 0, 30, alpha=0.1, color='green')
        ax3.set_ylabel('RSI', fontsize=10)
        ax3.set_xlabel('Time', fontsize=10)
        ax3.set_ylim([0, 100])
        ax3.grid(True, alpha=0.3)
        
        plt.tight_layout()
        
        # Save to BytesIO
        buf = BytesIO()
        plt.savefig(buf, format='png', dpi=100, bbox_inches='tight')
        buf.seek(0)
        plt.close()
        
        return buf
    except Exception as e:
        logger.error(f"Error creating chart: {e}")
        return None

def get_signal_from_indicators(df):
    """Generate trading signal from indicators"""
    try:
        latest = df.iloc[-1]
        prev = df.iloc[-2]
        
        signals = []
        score = 0
        
        # RSI Signal
        if latest['rsi'] < 30:
            signals.append("🟢 RSI Oversold - Bullish")
            score += 2
        elif latest['rsi'] > 70:
            signals.append("🔴 RSI Overbought - Bearish")
            score -= 2
        
        # MACD Signal
        if latest['macd'] > latest['macd_signal'] and prev['macd'] <= prev['macd_signal']:
            signals.append("🟢 MACD Bullish Crossover")
            score += 2
        elif latest['macd'] < latest['macd_signal'] and prev['macd'] >= prev['macd_signal']:
            signals.append("🔴 MACD Bearish Crossover")
            score -= 2
        
        # EMA Signal
        if latest['ema_20'] > latest['ema_50'] and prev['ema_20'] <= prev['ema_50']:
            signals.append("🟢 EMA Bullish Cross")
            score += 1
        elif latest['ema_20'] < latest['ema_50'] and prev['ema_20'] >= prev['ema_50']:
            signals.append("🔴 EMA Bearish Cross")
            score -= 1
        
        # Price vs Bollinger Bands
        if latest['close'] < latest['bb_low']:
            signals.append("🟢 Price Below Lower BB - Potential Bounce")
            score += 1
        elif latest['close'] > latest['bb_high']:
            signals.append("🔴 Price Above Upper BB - Potential Pullback")
            score -= 1
        
        # Overall Signal
        if score >= 3:
            overall = "🚀 STRONG BUY"
        elif score >= 1:
            overall = "🟢 BUY"
        elif score <= -3:
            overall = "💥 STRONG SELL"
        elif score <= -1:
            overall = "🔴 SELL"
        else:
            overall = "⚪ NEUTRAL"
        
        return {
            'signals': signals if signals else ["No clear signals"],
            'overall': overall,
            'score': score
        }
    except Exception as e:
        logger.error(f"Error generating signal: {e}")
        return {'signals': ["Error analyzing"], 'overall': "⚪ NEUTRAL", 'score': 0}

# ==================== BOT COMMANDS ====================
def start(update: Update, context: CallbackContext):
    """Start command"""
    user = update.effective_user
    db.add_user(user.id, user.username, user.first_name)
    
    keyboard = [
        [InlineKeyboardButton("💰 Check Price", callback_data='menu_price'),
         InlineKeyboardButton("📊 Portfolio", callback_data='menu_portfolio')],
        [InlineKeyboardButton("🔔 Alerts", callback_data='menu_alerts'),
         InlineKeyboardButton("⭐ Watchlist", callback_data='menu_watchlist')],
        [InlineKeyboardButton("📈 Signals", callback_data='menu_signals'),
         InlineKeyboardButton("🔥 Top Coins", callback_data='menu_top')],
        [InlineKeyboardButton("📉 Futures Data", callback_data='menu_futures'),
         InlineKeyboardButton("❓ Help", callback_data='menu_help')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    welcome_text = f"""
🤖 <b>Welcome to Crypto Futures Bot</b> 🚀

Hi {user.first_name}! I'm your advanced crypto trading assistant.

<b>Features:</b>
✅ Real-time Binance Futures prices
✅ Technical analysis & signals
✅ Portfolio tracking
✅ Price alerts
✅ Funding rates & Open Interest
✅ Long/Short ratios
✅ Top gainers/losers

Click a button below to get started!
    """
    
    update.message.reply_text(
        welcome_text,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML
    )

def help_command(update: Update, context: CallbackContext):
    """Help command"""
    help_text = """
📚 <b>Bot Commands Guide</b>

<b>Price & Market Data:</b>
/price SYMBOL - Get current price
/chart SYMBOL - Price chart with indicators
/top - Top 10 coins by volume
/gainers - Top gainers 24h
/losers - Top losers 24h

<b>Technical Analysis:</b>
/signal SYMBOL - Trading signals
/rsi SYMBOL - RSI indicator
/macd SYMBOL - MACD indicator

<b>Futures Data:</b>
/funding SYMBOL - Funding rate
/oi SYMBOL - Open interest
/longshort SYMBOL - Long/Short ratio
/liquidation - Recent liquidations

<b>Portfolio:</b>
/portfolio - View your portfolio
/add SYMBOL AMOUNT PRICE - Add position
/remove SYMBOL - Remove position

<b>Alerts:</b>
/alert SYMBOL PRICE above/below - Set alert
/alerts - View your alerts
/removealert ID - Remove alert

<b>Watchlist:</b>
/watchlist - View watchlist
/addwatch SYMBOL - Add to watchlist
/removewatch SYMBOL - Remove from watchlist

<b>Examples:</b>
/price BTC/USDT
/signal ETH/USDT
/add BTC/USDT 0.5 45000
/alert BTC/USDT 50000 above

💡 All symbols must include /USDT (e.g., BTC/USDT)
    """
    
    query = update.callback_query
    if query:
        query.answer()
        query.edit_message_text(help_text, parse_mode=ParseMode.HTML)
    else:
        update.message.reply_text(help_text, parse_mode=ParseMode.HTML)

def price_command(update: Update, context: CallbackContext):
    """Get current price"""
    if not context.args:
        update.message.reply_text("❌ Usage: /price SYMBOL\nExample: /price BTC/USDT")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    # Show loading message
    msg = update.message.reply_text(f"⏳ Fetching data for {symbol}...")
    
    ticker = binance.get_ticker(symbol)
    if not ticker:
        msg.edit_text(f"❌ Could not fetch data for {symbol}")
        return
    
    funding = binance.get_funding_rate(symbol)
    oi = binance.get_open_interest(symbol)
    ls_ratio = binance.get_long_short_ratio(symbol)
    
    price_text = f"""
💰 <b>{symbol}</b>

<b>Price:</b> ${ticker['last']:,.4f}
<b>24h Change:</b> {format_percentage(ticker['percentage'])}
<b>24h High:</b> ${ticker['high']:,.4f}
<b>24h Low:</b> ${ticker['low']:,.4f}
<b>24h Volume:</b> {format_number(ticker['quoteVolume'])}

<b>Bid:</b> ${ticker['bid']:,.4f}
<b>Ask:</b> ${ticker['ask']:,.4f}
<b>Spread:</b> ${ticker['ask'] - ticker['bid']:.4f}
"""
    
    if funding:
        funding_rate = funding.get('fundingRate', 0) * 100
        funding_emoji = "🟢" if funding_rate >= 0 else "🔴"
        price_text += f"\n<b>Funding Rate:</b> {funding_emoji} {funding_rate:.4f}%"
    
    if oi:
        price_text += f"\n<b>Open Interest:</b> {format_number(oi['openInterestAmount'])}"
    
    if ls_ratio:
        ratio = ls_ratio['longShortRatio']
        ratio_emoji = "🟢" if ratio > 1 else "🔴"
        price_text += f"\n<b>Long/Short Ratio:</b> {ratio_emoji} {ratio:.2f}"
        price_text += f"\n<b>Long:</b> {ls_ratio['longAccount']:.2f}% | <b>Short:</b> {ls_ratio['shortAccount']:.2f}%"
    
    price_text += f"\n\n🕐 <i>Updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</i>"
    
    keyboard = [
        [InlineKeyboardButton("📈 Chart", callback_data=f'chart_{symbol}'),
         InlineKeyboardButton("🎯 Signal", callback_data=f'signal_{symbol}')],
        [InlineKeyboardButton("🔔 Set Alert", callback_data=f'setalert_{symbol}'),
         InlineKeyboardButton("⭐ Add to Watchlist", callback_data=f'addwatch_{symbol}')],
        [InlineKeyboardButton("🔄 Refresh", callback_data=f'price_{symbol}')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    msg.edit_text(price_text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)

def chart_command(update: Update, context: CallbackContext):
    """Generate price chart"""
    if not context.args:
        update.message.reply_text("❌ Usage: /chart SYMBOL [timeframe]\nExample: /chart BTC/USDT 1h")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    timeframe = context.args[1] if len(context.args) > 1 else '1h'
    
    msg = update.message.reply_text(f"⏳ Generating chart for {symbol}...")
    
    df = binance.get_klines(symbol, timeframe, limit=100)
    if df is None or df.empty:
        msg.edit_text(f"❌ Could not fetch chart data for {symbol}")
        return
    
    df = binance.calculate_technical_indicators(df)
    chart_buf = create_price_chart(df, symbol)
    
    if chart_buf:
        latest = df.iloc[-1]
        caption = f"""
📊 <b>{symbol} - {timeframe} Chart</b>

💰 Price: ${latest['close']:,.4f}
📈 RSI: {latest['rsi']:.2f}
📉 MACD: {latest['macd']:.4f}
        """
        
        context.bot.delete_message(chat_id=msg.chat_id, message_id=msg.message_id)
        update.message.reply_photo(
            photo=chart_buf,
            caption=caption,
            parse_mode=ParseMode.HTML
        )
    else:
        msg.edit_text("❌ Error generating chart")

def signal_command(update: Update, context: CallbackContext):
    """Get trading signals"""
    if not context.args:
        update.message.reply_text("❌ Usage: /signal SYMBOL\nExample: /signal BTC/USDT")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    msg = update.message.reply_text(f"⏳ Analyzing {symbol}...")
    
    df = binance.get_klines(symbol, '1h', limit=100)
    if df is None or df.empty:
        msg.edit_text(f"❌ Could not fetch data for {symbol}")
        return
    
    df = binance.calculate_technical_indicators(df)
    signal_data = get_signal_from_indicators(df)
    latest = df.iloc[-1]
    
    signal_text = f"""
🎯 <b>Trading Signals - {symbol}</b>

<b>Overall Signal:</b> {signal_data['overall']}
<b>Signal Score:</b> {signal_data['score']}

<b>Technical Indicators:</b>
📊 RSI: {latest['rsi']:.2f}
📈 MACD: {latest['macd']:.4f}
🔵 Signal: {latest['macd_signal']:.4f}
📉 EMA 20: ${latest['ema_20']:,.4f}
📉 EMA 50: ${latest['ema_50']:,.4f}

<b>Signals Detected:</b>
"""
    
    for sig in signal_data['signals']:
        signal_text += f"• {sig}\n"
    
    signal_text += f"\n⚠️ <i>This is not financial advice. DYOR!</i>"
    
    keyboard = [
        [InlineKeyboardButton("📊 View Chart", callback_data=f'chart_{symbol}'),
         InlineKeyboardButton("💰 Check Price", callback_data=f'price_{symbol}')],
        [InlineKeyboardButton("🔄 Refresh", callback_data=f'signal_{symbol}')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    msg.edit_text(signal_text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)

def top_command(update: Update, context: CallbackContext):
    """Get top coins by volume"""
    msg = update.message.reply_text("⏳ Fetching top coins...")
    
    top_symbols = binance.get_top_symbols(10)
    if not top_symbols:
        msg.edit_text("❌ Could not fetch top coins")
        return
    
    top_text = "🔥 <b>Top 10 Coins by Volume</b>\n\n"
    
    for i, symbol in enumerate(top_symbols, 1):
        ticker = binance.get_ticker(symbol)
        if ticker:
            top_text += f"{i}. <b>{symbol}</b>\n"
            top_text += f"   ${ticker['last']:,.4f} {format_percentage(ticker['percentage'])}\n"
            top_text += f"   Vol: {format_number(ticker['quoteVolume'])}\n\n"
    
    msg.edit_text(top_text, parse_mode=ParseMode.HTML)

def portfolio_command(update: Update, context: CallbackContext):
    """View portfolio"""
    user_id = update.effective_user.id
    portfolio = db.get_portfolio(user_id)
    
    if not portfolio:
        update.message.reply_text(
            "📊 Your portfolio is empty!\n\n"
            "Add positions with:\n"
            "/add SYMBOL AMOUNT PRICE\n\n"
            "Example: /add BTC/USDT 0.5 45000"
        )
        return
    
    total_value = 0
    total_cost = 0
    portfolio_text = "💼 <b>Your Portfolio</b>\n\n"
    
    for symbol, amount, avg_price in portfolio:
        ticker = binance.get_ticker(symbol)
        if ticker:
            current_price = ticker['last']
            position_value = amount * current_price
            position_cost = amount * avg_price
            pnl = position_value - position_cost
            pnl_pct = (pnl / position_cost) * 100
            
            total_value += position_value
            total_cost += position_cost
            
            portfolio_text += f"<b>{symbol}</b>\n"
            portfolio_text += f"Amount: {amount:.8f}\n"
            portfolio_text += f"Avg Price: ${avg_price:,.4f}\n"
            portfolio_text += f"Current: ${current_price:,.4f}\n"
            portfolio_text += f"Value: ${position_value:,.2f}\n"
            portfolio_text += f"PnL: ${pnl:,.2f} ({pnl_pct:+.2f}%)\n"
            portfolio_text += "─────────────\n"
    
    total_pnl = total_value - total_cost
    total_pnl_pct = (total_pnl / total_cost) * 100 if total_cost > 0 else 0
    
    portfolio_text += f"\n<b>Total Value:</b> ${total_value:,.2f}\n"
    portfolio_text += f"<b>Total Cost:</b> ${total_cost:,.2f}\n"
    portfolio_text += f"<b>Total PnL:</b> ${total_pnl:,.2f} ({total_pnl_pct:+.2f}%)"
    
    update.message.reply_text(portfolio_text, parse_mode=ParseMode.HTML)

def add_portfolio_command(update: Update, context: CallbackContext):
    """Add position to portfolio"""
    if len(context.args) < 3:
        update.message.reply_text(
            "❌ Usage: /add SYMBOL AMOUNT PRICE\n"
            "Example: /add BTC/USDT 0.5 45000"
        )
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    try:
        amount = float(context.args[1])
        avg_price = float(context.args[2])
    except ValueError:
        update.message.reply_text("❌ Invalid amount or price")
        return
    
    user_id = update.effective_user.id
    db.add_portfolio(user_id, symbol, amount, avg_price)
    
    update.message.reply_text(
        f"✅ Added to portfolio:\n"
        f"{symbol}\n"
        f"Amount: {amount}\n"
        f"Avg Price: ${avg_price:,.4f}"
    )

def remove_portfolio_command(update: Update, context: CallbackContext):
    """Remove position from portfolio"""
    if not context.args:
        update.message.reply_text("❌ Usage: /remove SYMBOL\nExample: /remove BTC/USDT")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    user_id = update.effective_user.id
    db.remove_portfolio(user_id, symbol)
    
    update.message.reply_text(f"✅ Removed {symbol} from portfolio")

def alert_command(update: Update, context: CallbackContext):
    """Set price alert"""
    if len(context.args) < 3:
        update.message.reply_text(
            "❌ Usage: /alert SYMBOL PRICE above/below\n"
            "Example: /alert BTC/USDT 50000 above"
        )
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    try:
        target_price = float(context.args[1])
    except ValueError:
        update.message.reply_text("❌ Invalid price")
        return
    
    condition = context.args[2].lower()
    if condition not in ['above', 'below']:
        update.message.reply_text("❌ Condition must be 'above' or 'below'")
        return
    
    user_id = update.effective_user.id
    db.add_alert(user_id, symbol, target_price, condition)
    
    update.message.reply_text(
        f"🔔 Alert set!\n"
        f"{symbol}\n"
        f"Target: ${target_price:,.4f}\n"
        f"Condition: {condition}"
    )

def alerts_command(update: Update, context: CallbackContext):
    """View all alerts"""
    user_id = update.effective_user.id
    alerts = db.get_alerts(user_id)
    
    if not alerts:
        update.message.reply_text("🔔 You have no active alerts")
        return
    
    alerts_text = "🔔 <b>Your Active Alerts</b>\n\n"
    
    for alert_id, symbol, target_price, condition in alerts:
        alerts_text += f"ID: {alert_id}\n"
        alerts_text += f"{symbol}\n"
        alerts_text += f"Target: ${target_price:,.4f} ({condition})\n"
        alerts_text += "─────────────\n"
    
    alerts_text += "\nRemove alert: /removealert ID"
    
    update.message.reply_text(alerts_text, parse_mode=ParseMode.HTML)

def remove_alert_command(update: Update, context: CallbackContext):
    """Remove alert"""
    if not context.args:
        update.message.reply_text("❌ Usage: /removealert ID")
        return
    
    try:
        alert_id = int(context.args[0])
    except ValueError:
        update.message.reply_text("❌ Invalid alert ID")
        return
    
    db.deactivate_alert(alert_id)
    update.message.reply_text(f"✅ Alert {alert_id} removed")

def watchlist_command(update: Update, context: CallbackContext):
    """View watchlist"""
    user_id = update.effective_user.id
    watchlist = db.get_watchlist(user_id)
    
    if not watchlist:
        update.message.reply_text(
            "⭐ Your watchlist is empty!\n\n"
            "Add coins with:\n"
            "/addwatch SYMBOL"
        )
        return
    
    watchlist_text = "⭐ <b>Your Watchlist</b>\n\n"
    
    for symbol in watchlist:
        ticker = binance.get_ticker(symbol)
        if ticker:
            watchlist_text += f"<b>{symbol}</b>\n"
            watchlist_text += f"${ticker['last']:,.4f} {format_percentage(ticker['percentage'])}\n"
            watchlist_text += "─────────────\n"
    
    update.message.reply_text(watchlist_text, parse_mode=ParseMode.HTML)

def add_watchlist_command(update: Update, context: CallbackContext):
    """Add to watchlist"""
    if not context.args:
        update.message.reply_text("❌ Usage: /addwatch SYMBOL\nExample: /addwatch BTC/USDT")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    user_id = update.effective_user.id
    db.add_watchlist(user_id, symbol)
    
    update.message.reply_text(f"⭐ Added {symbol} to watchlist")

def remove_watchlist_command(update: Update, context: CallbackContext):
    """Remove from watchlist"""
    if not context.args:
        update.message.reply_text("❌ Usage: /removewatch SYMBOL")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    user_id = update.effective_user.id
    db.remove_watchlist(user_id, symbol)
    
    update.message.reply_text(f"✅ Removed {symbol} from watchlist")

def funding_command(update: Update, context: CallbackContext):
    """Get funding rate"""
    if not context.args:
        update.message.reply_text("❌ Usage: /funding SYMBOL\nExample: /funding BTC/USDT")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    funding = binance.get_funding_rate(symbol)
    if not funding:
        update.message.reply_text(f"❌ Could not fetch funding rate for {symbol}")
        return
    
    funding_rate = funding.get('fundingRate', 0) * 100
    funding_time = funding.get('fundingTimestamp')
    
    funding_emoji = "🟢" if funding_rate >= 0 else "🔴"
    
    funding_text = f"""
💸 <b>Funding Rate - {symbol}</b>

<b>Current Rate:</b> {funding_emoji} {funding_rate:.4f}%
<b>Next Funding:</b> {datetime.fromtimestamp(funding_time/1000).strftime('%Y-%m-%d %H:%M:%S')}

<i>Positive rate = Longs pay Shorts
Negative rate = Shorts pay Longs</i>
    """
    
    update.message.reply_text(funding_text, parse_mode=ParseMode.HTML)

def oi_command(update: Update, context: CallbackContext):
    """Get open interest"""
    if not context.args:
        update.message.reply_text("❌ Usage: /oi SYMBOL\nExample: /oi BTC/USDT")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    oi = binance.get_open_interest(symbol)
    if not oi:
        update.message.reply_text(f"❌ Could not fetch open interest for {symbol}")
        return
    
    oi_text = f"""
📊 <b>Open Interest - {symbol}</b>

<b>Open Interest:</b> {format_number(oi['openInterestAmount'])}

<i>Open Interest represents the total number of outstanding derivative contracts.</i>
    """
    
    update.message.reply_text(oi_text, parse_mode=ParseMode.HTML)

def longshort_command(update: Update, context: CallbackContext):
    """Get long/short ratio"""
    if not context.args:
        update.message.reply_text("❌ Usage: /longshort SYMBOL\nExample: /longshort BTC/USDT")
        return
    
    symbol = context.args[0].upper()
    if '/USDT' not in symbol:
        symbol = symbol + '/USDT'
    
    ls_ratio = binance.get_long_short_ratio(symbol)
    if not ls_ratio:
        update.message.reply_text(f"❌ Could not fetch long/short ratio for {symbol}")
        return
    
    ratio = ls_ratio['longShortRatio']
    ratio_emoji = "🟢" if ratio > 1 else "🔴"
    
    ls_text = f"""
⚖️ <b>Long/Short Ratio - {symbol}</b>

<b>Ratio:</b> {ratio_emoji} {ratio:.2f}
<b>Long Accounts:</b> {ls_ratio['longAccount']:.2f}%
<b>Short Accounts:</b> {ls_ratio['shortAccount']:.2f}%

<i>Ratio > 1 = More longs than shorts
Ratio < 1 = More shorts than longs</i>
    """
    
    update.message.reply_text(ls_text, parse_mode=ParseMode.HTML)

# ==================== CALLBACK HANDLERS ====================
def button_callback(update: Update, context: CallbackContext):
    """Handle button callbacks"""
    query = update.callback_query
    query.answer()
    
    data = query.data
    
    if data.startswith('menu_'):
        menu_type = data.split('_')[1]
        
        if menu_type == 'help':
            help_command(update, context)
        elif menu_type == 'top':
            query.message.reply_text("⏳ Fetching top coins...")
            top_symbols = binance.get_top_symbols(10)
            if top_symbols:
                top_text = "🔥 <b>Top 10 Coins by Volume</b>\n\n"
                for i, symbol in enumerate(top_symbols, 1):
                    ticker = binance.get_ticker(symbol)
                    if ticker:
                        top_text += f"{i}. <b>{symbol}</b>\n"
                        top_text += f"   ${ticker['last']:,.4f} {format_percentage(ticker['percentage'])}\n"
                        top_text += f"   Vol: {format_number(ticker['quoteVolume'])}\n\n"
                query.edit_message_text(top_text, parse_mode=ParseMode.HTML)
    
    elif data.startswith('price_'):
        symbol = data.replace('price_', '')
        ticker = binance.get_ticker(symbol)
        
        if ticker:
            funding = binance.get_funding_rate(symbol)
            oi = binance.get_open_interest(symbol)
            ls_ratio = binance.get_long_short_ratio(symbol)
            
            price_text = f"""
💰 <b>{symbol}</b>

<b>Price:</b> ${ticker['last']:,.4f}
<b>24h Change:</b> {format_percentage(ticker['percentage'])}
<b>24h High:</b> ${ticker['high']:,.4f}
<b>24h Low:</b> ${ticker['low']:,.4f}
<b>24h Volume:</b> {format_number(ticker['quoteVolume'])}
"""
            
            if funding:
                funding_rate = funding.get('fundingRate', 0) * 100
                funding_emoji = "🟢" if funding_rate >= 0 else "🔴"
                price_text += f"\n<b>Funding Rate:</b> {funding_emoji} {funding_rate:.4f}%"
            
            if oi:
                price_text += f"\n<b>Open Interest:</b> {format_number(oi['openInterestAmount'])}"
            
            if ls_ratio:
                ratio = ls_ratio['longShortRatio']
                ratio_emoji = "🟢" if ratio > 1 else "🔴"
                price_text += f"\n<b>Long/Short:</b> {ratio_emoji} {ratio:.2f}"
            
            price_text += f"\n\n🕐 <i>Updated: {datetime.now().strftime('%H:%M:%S')}</i>"
            
            keyboard = [
                [InlineKeyboardButton("📈 Chart", callback_data=f'chart_{symbol}'),
                 InlineKeyboardButton("🎯 Signal", callback_data=f'signal_{symbol}')],
                [InlineKeyboardButton("🔄 Refresh", callback_data=f'price_{symbol}')]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            query.edit_message_text(price_text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    
    elif data.startswith('signal_'):
        symbol = data.replace('signal_', '')
        df = binance.get_klines(symbol, '1h', limit=100)
        
        if df is not None and not df.empty:
            df = binance.calculate_technical_indicators(df)
            signal_data = get_signal_from_indicators(df)
            latest = df.iloc[-1]
            
            signal_text = f"""
🎯 <b>Trading Signals - {symbol}</b>

<b>Overall:</b> {signal_data['overall']}

<b>Indicators:</b>
RSI: {latest['rsi']:.2f}
MACD: {latest['macd']:.4f}

<b>Signals:</b>
"""
            for sig in signal_data['signals']:
                signal_text += f"• {sig}\n"
            
            keyboard = [[InlineKeyboardButton("🔄 Refresh", callback_data=f'signal_{symbol}')]]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            query.edit_message_text(signal_text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)

# ==================== ALERT MONITOR ====================
class AlertMonitor:
    def __init__(self, updater):
        self.updater = updater
        self.running = False
    
    def start(self):
        """Start alert monitoring"""
        self.running = True
        thread = threading.Thread(target=self._monitor_loop)
        thread.daemon = True
        thread.start()
        logger.info("Alert monitor started")
    
    def stop(self):
        """Stop alert monitoring"""
        self.running = False
        logger.info("Alert monitor stopped")
    
    def _monitor_loop(self):
        """Main monitoring loop"""
        while self.running:
            try:
                alerts = db.get_all_active_alerts()
                
                for alert_id, user_id, symbol, target_price, condition in alerts:
                    ticker = binance.get_ticker(symbol)
                    
                    if ticker:
                        current_price = ticker['last']
                        triggered = False
                        
                        if condition == 'above' and current_price >= target_price:
                            triggered = True
                        elif condition == 'below' and current_price <= target_price:
                            triggered = True
                        
                        if triggered:
                            message = f"""
🔔 <b>PRICE ALERT TRIGGERED!</b>

<b>{symbol}</b>
Target: ${target_price:,.4f}
Current: ${current_price:,.4f}
Condition: {condition}

Alert has been removed.
                            """
                            
                            self.updater.bot.send_message(
                                chat_id=user_id,
                                text=message,
                                parse_mode=ParseMode.HTML
                            )
                            
                            db.deactivate_alert(alert_id)
                
                time.sleep(30)  # Check every 30 seconds
                
            except Exception as e:
                logger.error(f"Error in alert monitor: {e}")
                time.sleep(60)

# ==================== MAIN ====================
def main():
    """Start the bot"""
    # Create updater
    updater = Updater(TELEGRAM_TOKEN, use_context=True)
    dp = updater.dispatcher
    
    # Register commands
    dp.add_handler(CommandHandler("start", start))
    dp.add_handler(CommandHandler("help", help_command))
    dp.add_handler(CommandHandler("price", price_command))
    dp.add_handler(CommandHandler("chart", chart_command))
    dp.add_handler(CommandHandler("signal", signal_command))
    dp.add_handler(CommandHandler("top", top_command))
    dp.add_handler(CommandHandler("portfolio", portfolio_command))
    dp.add_handler(CommandHandler("add", add_portfolio_command))
    dp.add_handler(CommandHandler("remove", remove_portfolio_command))
    dp.add_handler(CommandHandler("alert", alert_command))
    dp.add_handler(CommandHandler("alerts", alerts_command))
    dp.add_handler(CommandHandler("removealert", remove_alert_command))
    dp.add_handler(CommandHandler("watchlist", watchlist_command))
    dp.add_handler(CommandHandler("addwatch", add_watchlist_command))
    dp.add_handler(CommandHandler("removewatch", remove_watchlist_command))
    dp.add_handler(CommandHandler("funding", funding_command))
    dp.add_handler(CommandHandler("oi", oi_command))
    dp.add_handler(CommandHandler("longshort", longshort_command))
    
    # Register callback handlers
    dp.add_handler(CallbackQueryHandler(button_callback))
    
    # Start alert monitor
    alert_monitor = AlertMonitor(updater)
    alert_monitor.start()
    
    # Start bot
    logger.info("Bot started!")
    updater.start_polling()
    updater.idle()
    
    # Stop alert monitor on shutdown
    alert_monitor.stop()

if __name__ == '__main__':
    main()
