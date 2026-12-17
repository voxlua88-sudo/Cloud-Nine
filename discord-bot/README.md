# Discord Bot

## Setup

1. Install the dependencies with `pip install -r requirements.txt`.
2. Paste your bot token into `.env` as the value of `DISCORD_TOKEN`.
3. In the Discord Developer Portal, enable **Server Members Intent** and **Message Content Intent** for your application.
4. In your server's **Server Settings > Roles**, place the bot's role above any roles it needs to assign, including reaction roles and the auto-role.
5. Run the bot with `python bot.py`.

The bot creates `bot_data.json` beside `bot.py` on first startup and stores its reaction-role, welcome-message, and auto-role configuration there.
