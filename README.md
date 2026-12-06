# 🌪 Vortex Welcome & Management Bot

Telegram bot (aiogram 3) with welcome cards, group moderation, force-join and an admin panel.

## Features
- 🎨 15 neon/cyber welcome image card themes (Pillow)
- ✏️ Customizable title, greeting, tagline, buttons, fonts
- 🔗 Force-join channels/groups (`/addfj`, `/removefj`, `/listfj`)
- 🛡 Moderation: ban, kick, mute, warn, promote, demote, pin, del
- 📢 `/tagall`, `.gm` / `.gn` / `.ge` greetings, sticker auto-reply
- 👑 Owner tools: `/stats`, `/broadcast`, `/addbotadmin`
- ♻️ Auto-restart on crash, SQLite storage

## Setup
```bash
git clone https://github.com/<your-username>/vortex-welcome-bot.git
cd vortex-welcome-bot
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env     # then edit .env
python bot.py
```

## Configuration (`.env`)
| Variable | Description |
|---|---|
| `BOT_TOKEN` | Token from [@BotFather](https://t.me/BotFather) |
| `OWNER_ID` | Your numeric Telegram user ID |

Button links (group/channel/bot/owner) can be changed from the in-bot `/admin` panel,
or edit the URLs near the top of `bot.py`.

## Usage
1. Add the bot to your group as admin (Delete Messages + Ban Users).
2. Send `/admin` in the group to open the control panel.

## Security
Never commit your `.env` or bot token. If a token leaks, revoke it via BotFather (`/revoke`).

## License
MIT
