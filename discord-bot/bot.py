import io
import json
import logging
import os
import time
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageOps
from dotenv import load_dotenv


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("discord_bot")

DATA_FILE = Path(__file__).with_name("bot_data.json")
STAFF_ROLE_ID = 1582522453471666216
DEFAULT_DATA: dict[str, Any] = {
    "reaction_roles": {},
    "welcome": None,
    "autorole": None,
    "antispam": {},
}

BG_PATH = Path(__file__).with_name("welcome_bg.png")
BANNER_SIZE = (800, 320)
AVATAR_SIZE = 120
AVATAR_X = (BANNER_SIZE[0] - AVATAR_SIZE) // 2
AVATAR_Y = 35
NAME_Y = 175
COUNT_Y = 225

BOLD_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\ariblk.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]

REGULAR_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
]


class DiscordBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.reactions = True

        super().__init__(command_prefix="!", intents=intents)
        if not DATA_FILE.exists():
            self.save_data(DEFAULT_DATA)
        with DATA_FILE.open("r", encoding="utf-8") as data_file:
            self.data: dict[str, Any] = json.load(data_file)

        for key, default in DEFAULT_DATA.items():
            self.data.setdefault(key, default.copy() if isinstance(default, dict) else default)

        self.anti_spam_timestamps: defaultdict[tuple[int, int], list[float]] = defaultdict(list)

    def save_data(self, data: dict[str, Any] | None = None) -> None:
        if data is not None:
            self.data = data
        temporary_file = DATA_FILE.with_suffix(".tmp")
        with temporary_file.open("w", encoding="utf-8") as data_file:
            json.dump(self.data, data_file, indent=2)
            data_file.write("\n")
        temporary_file.replace(DATA_FILE)

    async def setup_hook(self) -> None:
        synced = await self.tree.sync()
        logger.info("Synced %d application command(s).", len(synced))


bot = DiscordBot()


async def has_staff_access(interaction: discord.Interaction) -> bool:
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        return False

    return (
        member.id == guild.owner_id
        or member.guild_permissions.administrator
        or any(role.id == STAFF_ROLE_ID for role in member.roles)
    )


def ordinal(number: int) -> str:
    if 11 <= number % 100 <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def format_welcome_message(member: discord.Member, welcome: dict[str, Any]) -> str:
    return str(welcome["message"]).replace("{user}", member.mention)


def load_font(candidates: list[str], size: int):
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


async def create_welcome_banner(member: discord.Member) -> discord.File:
    if BG_PATH.exists():
        background = Image.open(BG_PATH).convert("RGB")
    else:
        background = Image.new("RGB", BANNER_SIZE, (30, 30, 40))
    background = ImageOps.fit(background, BANNER_SIZE, Image.LANCZOS)

    # Subtle dark overlay so text stays readable over any background image.
    overlay = Image.new("RGBA", BANNER_SIZE, (0, 0, 0, 90))
    banner = Image.alpha_composite(background.convert("RGBA"), overlay).convert("RGB")

    # Member avatar: download display_avatar (falls back to default_avatar),
    # crop to a 120x120 circle with a crisp white border.
    avatar_data = await member.display_avatar.read()
    avatar = Image.open(io.BytesIO(avatar_data)).convert("RGB")
    crop = min(avatar.size)
    avatar = avatar.crop(
        (
            (avatar.width - crop) // 2,
            (avatar.height - crop) // 2,
            (avatar.width + crop) // 2,
            (avatar.height + crop) // 2,
        )
    ).resize((AVATAR_SIZE, AVATAR_SIZE), Image.LANCZOS)

    mask = Image.new("L", (AVATAR_SIZE, AVATAR_SIZE), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, AVATAR_SIZE - 1, AVATAR_SIZE - 1), fill=255)
    banner.paste(avatar, (AVATAR_X, AVATAR_Y), mask)

    draw = ImageDraw.Draw(banner)
    draw.ellipse(
        (
            AVATAR_X + 6,
            AVATAR_Y + 6,
            AVATAR_X + AVATAR_SIZE - 6,
            AVATAR_Y + AVATAR_SIZE - 6,
        ),
        outline=(255, 255, 255),
        width=6,
    )

    # Member name: large bold white text, centered horizontally.
    name_font = load_font(BOLD_FONT_CANDIDATES, 56)
    name = member.display_name
    name_bbox = draw.textbbox((0, 0), name, font=name_font)
    draw.text(
        ((BANNER_SIZE[0] - (name_bbox[2] - name_bbox[0])) / 2, NAME_Y),
        name,
        font=name_font,
        fill=(255, 255, 255),
    )

    # Member count line: cleaner lighter text, centered horizontally.
    count_font = load_font(REGULAR_FONT_CANDIDATES, 32)
    count_text = f"You are our {ordinal(member.guild.member_count)} member"
    count_bbox = draw.textbbox((0, 0), count_text, font=count_font)
    draw.text(
        ((BANNER_SIZE[0] - (count_bbox[2] - count_bbox[0])) / 2, COUNT_Y),
        count_text,
        font=count_font,
        fill=(224, 224, 224),
    )

    buffer = io.BytesIO()
    banner.save(buffer, format="PNG")
    buffer.seek(0)
    return discord.File(buffer, filename="welcome.png")


@bot.tree.command(name="reactionrole", description="Create an embed that grants a role when members react.")
@app_commands.describe(
    emoji="Emoji users will react with",
    text="Text to display in the embed",
    color="Optional embed side-bar hex color, such as #5865F2",
)
@app_commands.check(has_staff_access)
async def reactionrole(
    interaction: discord.Interaction,
    emoji: str,
    role: discord.Role,
    text: str,
    color: str | None = None,
) -> None:
    if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "This command can only be used in a text channel or thread.",
            ephemeral=True,
        )
        return

    reaction_emoji = discord.PartialEmoji.from_str(emoji)
    description = text.strip()
    if not description:
        await interaction.response.send_message(
            "Embed text cannot be blank.",
            ephemeral=True,
        )
        return
    mapping_line = f"{reaction_emoji} — **{role.name}**"
    panel_description = f"{description}\n\n{mapping_line}"
    if len(panel_description) > 4096:
        await interaction.response.send_message(
            "Embed text and role list must fit within 4096 characters.",
            ephemeral=True,
        )
        return

    embed_color = discord.Colour.blurple()
    if color is not None:
        hex_color = color.removeprefix("#")
        if len(hex_color) != 6 or any(
            character not in "0123456789abcdefABCDEF" for character in hex_color
        ):
            await interaction.response.send_message(
                "Color must be a six-digit hex value, such as #5865F2.",
                ephemeral=True,
            )
            return
        embed_color = discord.Colour(int(hex_color, 16))

    embed = discord.Embed(
        description=panel_description,
        color=embed_color,
    )

    await interaction.response.defer(ephemeral=True)
    try:
        target_message = await interaction.channel.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        await interaction.followup.send(
            "I couldn't send the reaction-role embed. Check my channel permissions.",
            ephemeral=True,
        )
        return

    try:
        await target_message.add_reaction(reaction_emoji)
    except (discord.HTTPException, discord.Forbidden):
        try:
            await target_message.delete()
        except discord.HTTPException:
            logger.exception("Failed to remove incomplete reaction-role embed %s.", target_message.id)
        await interaction.followup.send(
            "I sent the embed but couldn't add its reaction. Check that the emoji is valid and I can use it.",
            ephemeral=True,
        )
        return

    message_roles = bot.data["reaction_roles"].setdefault(str(target_message.id), {})
    message_roles[str(reaction_emoji)] = role.id
    bot.save_data()
    await interaction.followup.send(
        f"Reaction-role embed created for {role.mention}: {target_message.jump_url}",
        ephemeral=True,
    )


@bot.tree.command(name="addreactionrole", description="Add another emoji-role pair to a reaction-role panel.")
@app_commands.describe(
    message_id="ID of the bot's reaction-role message in this channel",
    emoji="Additional emoji users will react with",
)
@app_commands.check(has_staff_access)
async def addreactionrole(
    interaction: discord.Interaction,
    message_id: str,
    emoji: str,
    role: discord.Role,
) -> None:
    if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "This command can only be used in a text channel or thread.",
            ephemeral=True,
        )
        return

    try:
        target_message_id = int(message_id)
    except ValueError:
        await interaction.response.send_message("Message ID must be a number.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    try:
        target_message = await interaction.channel.fetch_message(target_message_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        await interaction.followup.send(
            "I couldn't fetch that message. Check the ID and my channel permissions.",
            ephemeral=True,
        )
        return

    if bot.user is None or target_message.author.id != bot.user.id:
        await interaction.followup.send(
            "That message wasn't sent by this bot.",
            ephemeral=True,
        )
        return

    message_key = str(target_message.id)
    message_roles = bot.data["reaction_roles"].get(message_key)
    if not message_roles or not target_message.embeds:
        await interaction.followup.send(
            "That message isn't a configured reaction-role panel.",
            ephemeral=True,
        )
        return

    reaction_emoji = discord.PartialEmoji.from_str(emoji)
    emoji_key = str(reaction_emoji)
    if emoji_key in message_roles:
        await interaction.followup.send(
            "That emoji already has a role on this panel.",
            ephemeral=True,
        )
        return

    embed = target_message.embeds[0].copy()
    mapping_line = f"{reaction_emoji} — **{role.name}**"
    description = f"{embed.description or ''}\n{mapping_line}"
    if len(description) > 4096:
        await interaction.followup.send(
            "This panel has no room for another role entry; embed descriptions are limited to 4096 characters.",
            ephemeral=True,
        )
        return
    embed.description = description

    message_roles[emoji_key] = role.id
    bot.save_data()

    reaction_added = False
    try:
        await target_message.add_reaction(reaction_emoji)
        reaction_added = True
        await target_message.edit(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        message_roles.pop(emoji_key, None)
        bot.save_data()
        if reaction_added and bot.user is not None:
            try:
                await target_message.remove_reaction(reaction_emoji, bot.user)
            except discord.HTTPException:
                logger.exception("Failed to remove incomplete reaction-role reaction from %s.", target_message.id)
        await interaction.followup.send(
            "I couldn't add that emoji and update the panel. Check that the emoji is valid and I can manage reactions and messages.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        f"Added {reaction_emoji} for {role.mention} to the panel: {target_message.jump_url}",
        ephemeral=True,
    )


@bot.tree.command(name="setwelcome", description="Configure the server welcome message.")
@app_commands.describe(color="Optional hex color, such as #5865F2")
@app_commands.check(has_staff_access)
async def setwelcome(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    message: str,
    color: str | None = None,
) -> None:
    embed_color = 0x5865F2
    if color is not None:
        hex_color = color.removeprefix("#")
        if len(hex_color) != 6 or any(
            character not in "0123456789abcdefABCDEF" for character in hex_color
        ):
            await interaction.response.send_message(
                "Color must be a six-digit hex value, such as #5865F2.",
                ephemeral=True,
            )
            return
        embed_color = int(hex_color, 16)

    bot.data["welcome"] = {
        "channel_id": channel.id,
        "message": message,
        "color": embed_color,
    }
    bot.save_data()
    await interaction.response.send_message("Welcome message saved.", ephemeral=True)


@bot.tree.command(name="testwelcome", description="Preview the welcome banner and message.")
@app_commands.check(has_staff_access)
async def testwelcome(interaction: discord.Interaction) -> None:
    welcome = bot.data.get("welcome")
    if not welcome:
        await interaction.response.send_message(
            "Configure a welcome message with /setwelcome first.",
            ephemeral=True,
        )
        return
    if not isinstance(interaction.user, discord.Member) or interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return

    try:
        banner = await create_welcome_banner(interaction.user)
        await interaction.response.send_message(
            content=format_welcome_message(interaction.user, welcome),
            file=banner,
            ephemeral=True,
        )
    except discord.HTTPException:
        logger.exception("Failed to generate or send the test welcome banner.")
        message = "Failed to generate the welcome banner. Please try again later."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


@bot.tree.command(name="setautorole", description="Set the role given to new members.")
@app_commands.check(has_staff_access)
async def setautorole(interaction: discord.Interaction, role: discord.Role) -> None:
    bot.data["autorole"] = role.id
    bot.save_data()
    await interaction.response.send_message(
        f"Auto-role set to {role.mention}.",
        ephemeral=True,
    )


@bot.tree.command(name="kick", description="Kick a member from the server.")
@app_commands.describe(member="Member to kick", reason="Reason for the kick")
@app_commands.check(has_staff_access)
async def kick(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided") -> None:
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    if member == interaction.user:
        await interaction.response.send_message("You cannot kick yourself.", ephemeral=True)
        return
    if (
        member.top_role >= interaction.user.top_role
        and interaction.user != interaction.guild.owner
    ):
        await interaction.response.send_message(
            "You cannot kick someone with an equal or higher role than you.",
            ephemeral=True,
        )
        return
    try:
        await member.kick(reason=reason)
        await interaction.response.send_message(
            f"Kicked {member.mention}. Reason: {reason}",
            ephemeral=True,
        )
    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to kick that member (their role may be higher than mine).",
            ephemeral=True,
        )
    except discord.HTTPException:
        logger.exception("Failed to kick member %s in guild %s", member.id, interaction.guild.id)
        await interaction.response.send_message("Failed to kick the member.", ephemeral=True)


@bot.tree.command(name="ban", description="Ban a member from the server.")
@app_commands.describe(member="Member to ban", reason="Reason for the ban")
@app_commands.check(has_staff_access)
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided") -> None:
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    if member == interaction.user:
        await interaction.response.send_message("You cannot ban yourself.", ephemeral=True)
        return
    if (
        member.top_role >= interaction.user.top_role
        and interaction.user != interaction.guild.owner
    ):
        await interaction.response.send_message(
            "You cannot ban someone with an equal or higher role than you.",
            ephemeral=True,
        )
        return
    try:
        await member.ban(reason=reason)
        await interaction.response.send_message(
            f"Banned {member.mention}. Reason: {reason}",
            ephemeral=True,
        )
    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to ban that member (their role may be higher than mine).",
            ephemeral=True,
        )
    except discord.HTTPException:
        logger.exception("Failed to ban member %s in guild %s", member.id, interaction.guild.id)
        await interaction.response.send_message("Failed to ban the member.", ephemeral=True)


@bot.tree.command(name="timeout", description="Timeout a member for a number of minutes.")
@app_commands.describe(member="Member to timeout", minutes="Duration in minutes (1-40320)", reason="Reason for the timeout")
@app_commands.check(has_staff_access)
async def timeout_cmd(
    interaction: discord.Interaction,
    member: discord.Member,
    minutes: int,
    reason: str = "No reason provided",
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    if not 1 <= minutes <= 40320:
        await interaction.response.send_message(
            "Minutes must be between 1 and 40320 (28 days).",
            ephemeral=True,
        )
        return
    try:
        await member.timeout_for(timedelta(minutes=minutes), reason=reason)
        await interaction.response.send_message(
            f"Timed out {member.mention} for {minutes} minute(s). Reason: {reason}",
            ephemeral=True,
        )
    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to timeout that member (their role may be higher than mine).",
            ephemeral=True,
        )
    except discord.HTTPException:
        logger.exception("Failed to timeout member %s in guild %s", member.id, interaction.guild.id)
        await interaction.response.send_message("Failed to timeout the member.", ephemeral=True)


@bot.tree.command(name="antispam", description="Enable or disable anti-spam protection for this server.")
@app_commands.describe(enabled="Whether anti-spam is enabled")
@app_commands.check(has_staff_access)
async def antispam(interaction: discord.Interaction, enabled: bool) -> None:
    if interaction.guild is None:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    antispam_cfg = bot.data.setdefault("antispam", {})
    antispam_cfg[str(interaction.guild.id)] = enabled
    bot.save_data()
    await interaction.response.send_message(
        f"Anti-spam {'enabled' if enabled else 'disabled'} for this server.",
        ephemeral=True,
    )


@bot.tree.command(name="purge", description="Delete up to 100 recent messages in this channel.")
@app_commands.describe(amount="Number of messages to delete (1-100)")
@app_commands.check(has_staff_access)
async def purge(interaction: discord.Interaction, amount: int) -> None:
    if not 1 <= amount <= 100:
        await interaction.response.send_message(
            "Amount must be between 1 and 100.",
            ephemeral=True,
        )
        return

    if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "This command can only be used in a text channel or thread.",
            ephemeral=True,
        )
        return

    try:
        deleted = await interaction.channel.purge(limit=amount)
    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to delete messages here.",
            ephemeral=True,
        )
        return
    except discord.HTTPException:
        logger.exception("Failed to purge messages in channel %s", interaction.channel.id)
        await interaction.response.send_message(
            "I couldn't delete messages because Discord returned an error.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Deleted {len(deleted)} message(s).",
        ephemeral=True,
    )


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent) -> None:
    if payload.guild_id is None or bot.user is None or payload.user_id == bot.user.id:
        return

    configured = bot.data["reaction_roles"].get(str(payload.message_id), {})
    role_id = configured.get(str(payload.emoji))
    if role_id is None:
        return

    guild = bot.get_guild(payload.guild_id)
    if guild is None:
        return

    member = payload.member or guild.get_member(payload.user_id)
    try:
        if member is None:
            member = await guild.fetch_member(payload.user_id)
        role = guild.get_role(int(role_id))
        if role is None:
            logger.warning("Configured reaction role %s no longer exists.", role_id)
            return
        await member.add_roles(role, reason="Reaction role")
    except discord.Forbidden:
        logger.warning("Missing permission to assign reaction role %s in guild %s.", role_id, guild.id)
    except discord.NotFound:
        logger.info("Reaction role member or role no longer exists in guild %s.", guild.id)
    except discord.HTTPException:
        logger.exception("Failed to assign reaction role in guild %s.", guild.id)


@bot.event
async def on_raw_reaction_remove(payload: discord.RawReactionActionEvent) -> None:
    if payload.guild_id is None or bot.user is None or payload.user_id == bot.user.id:
        return

    configured = bot.data["reaction_roles"].get(str(payload.message_id), {})
    role_id = configured.get(str(payload.emoji))
    if role_id is None:
        return

    guild = bot.get_guild(payload.guild_id)
    if guild is None:
        return

    try:
        member = guild.get_member(payload.user_id)
        if member is None:
            member = await guild.fetch_member(payload.user_id)
        role = guild.get_role(int(role_id))
        if role is None:
            logger.warning("Configured reaction role %s no longer exists.", role_id)
            return
        await member.remove_roles(role, reason="Reaction role removed")
    except discord.Forbidden:
        logger.warning("Missing permission to remove reaction role %s in guild %s.", role_id, guild.id)
    except discord.NotFound:
        logger.info("Reaction role member or role no longer exists in guild %s.", guild.id)
    except discord.HTTPException:
        logger.exception("Failed to remove reaction role in guild %s.", guild.id)


@bot.event
async def on_member_join(member: discord.Member) -> None:
    role_id = bot.data.get("autorole")
    if role_id is not None:
        role = member.guild.get_role(int(role_id))
        if role is None:
            logger.warning("Configured auto-role %s no longer exists.", role_id)
        else:
            try:
                await member.add_roles(role, reason="Configured auto-role")
            except discord.Forbidden:
                logger.warning("Missing permission to assign auto-role %s in guild %s.", role_id, member.guild.id)
            except discord.HTTPException:
                logger.exception("Failed to assign auto-role in guild %s.", member.guild.id)

    welcome = bot.data.get("welcome")
    if not welcome:
        return

    channel = bot.get_channel(int(welcome["channel_id"]))
    if not isinstance(channel, discord.TextChannel):
        logger.warning("Configured welcome channel %s is unavailable.", welcome["channel_id"])
        return

    try:
        banner = await create_welcome_banner(member)
        await channel.send(
            content=format_welcome_message(member, welcome),
            file=banner,
        )
    except discord.Forbidden:
        logger.warning("Missing permission to send welcome message in channel %s.", channel.id)
    except discord.HTTPException:
        logger.exception("Failed to send welcome message in channel %s.", channel.id)


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.guild is None or message.author.bot:
        return
    if not isinstance(message.author, discord.Member):
        return
    # Moderators/admins bypass anti-spam.
    if message.author.guild_permissions.manage_messages:
        return

    antispam_cfg = bot.data.get("antispam", {})
    if not antispam_cfg.get(str(message.guild.id), True):
        return

    now = time.time()
    key = (message.guild.id, message.author.id)
    timestamps = bot.anti_spam_timestamps[key]
    timestamps.append(now)
    timestamps[:] = [t for t in timestamps if now - t <= 5.0]

    if len(timestamps) >= 5:
        timestamps.clear()
        try:
            await message.author.timeout_for(timedelta(minutes=1), reason="Spam: 5+ messages within 5 seconds")
        except discord.Forbidden:
            logger.warning("Missing permission to timeout spammer %s in guild %s.", message.author.id, message.guild.id)
        except discord.HTTPException:
            logger.exception("Failed to timeout spammer %s in guild %s.", message.author.id, message.guild.id)
        try:
            await message.channel.send(
                f"{message.author.mention} Please slow down! You have been timed out for 1 minute for spamming.",
                delete_after=5,
            )
        except discord.HTTPException:
            pass


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    if isinstance(error, app_commands.MissingPermissions):
        message = "You don't have permission to use this command."
    elif isinstance(error, app_commands.CheckFailure):
        message = "Only the server owner, administrators, and members with the staff role can use bot commands."
    else:
        logger.error(
            "Application command failed.",
            exc_info=(type(error), error, error.__traceback__),
        )
        message = "The command failed unexpectedly. Please try again later."

    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


def main() -> None:
    load_dotenv()
    token = os.getenv("DISCORD_TOKEN")
    if not token or token == "PASTE_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("Set your Discord bot token in the DISCORD_TOKEN value in .env.")
    bot.run(token)


if __name__ == "__main__":
    main()
