"""Discord bot: posts each receipt with Approve / Deny buttons and handles the clicks."""

import io
import logging

import discord

from . import config, db, nextcloud, receipts

log = logging.getLogger("treasury.bot")

COLOURS = {"pending": 0xF1C40F, "approved": 0x2ECC71, "denied": 0xE74C3C}
STATUS_TEXT = {"pending": "Waiting for approval", "approved": "Approved", "denied": "Denied"}
DISCORD_FILE_LIMIT = 10 * 1024 * 1024


def build_embed(row) -> discord.Embed:
    status = row["status"]
    embed = discord.Embed(
        title=f"Receipt #{row['id']}: {row['description'][:200]}",
        colour=COLOURS.get(status, 0x95A5A6),
    )
    embed.add_field(name="Amount", value=f"{config.CURRENCY}{row['amount']}", inline=True)
    embed.add_field(name="Date of purchase", value=row["purchase_date"], inline=True)
    embed.add_field(name="Paid by", value=row["paid_by"], inline=True)
    submitter = (
        f"<@{row['submitter_id']}>" if row["submitter_id"].isdigit() else row["submitter_name"]
    )
    embed.add_field(name="Submitted by", value=submitter, inline=True)
    embed.add_field(
        name="Proof of payment", value="Attached" if row["proof_path"] else "None", inline=True
    )
    status_text = STATUS_TEXT.get(status, status)
    if row["decided_by"]:
        status_text += f" by {row['decided_by']}"
    if row["decision_note"]:
        status_text += f"\nReason: {row['decision_note']}"
    embed.add_field(name="Status", value=status_text, inline=False)
    folder = row["receipt_path"].rsplit("/", 1)[0]
    embed.add_field(
        name="Nextcloud",
        value=f"[{row['receipt_path'].rsplit('/', 1)[-1]}]({nextcloud.folder_link(folder)})",
        inline=False,
    )
    return embed


def is_approver(member: discord.abc.User) -> bool:
    if not isinstance(member, discord.Member):
        return False
    if config.DISCORD_APPROVER_ROLE_ID:
        return any(role.id == config.DISCORD_APPROVER_ROLE_ID for role in member.roles)
    return member.guild_permissions.manage_guild


class DecisionButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"receipt:(?P<action>approve|deny):(?P<id>\d+)",
):
    """Persistent button; survives restarts because state is in the custom_id."""

    def __init__(self, action: str, receipt_id: int, disabled: bool = False):
        approve = action == "approve"
        super().__init__(
            discord.ui.Button(
                label="Approve" if approve else "Deny",
                style=discord.ButtonStyle.success if approve else discord.ButtonStyle.danger,
                custom_id=f"receipt:{action}:{receipt_id}",
                disabled=disabled,
            )
        )
        self.action = action
        self.receipt_id = receipt_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["action"], int(match["id"]))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if is_approver(interaction.user):
            return True
        await interaction.response.send_message(
            "Only treasurers can approve or deny receipts.", ephemeral=True
        )
        return False

    async def callback(self, interaction: discord.Interaction):
        if self.action == "deny":
            await interaction.response.send_modal(DenyModal(self.receipt_id))
            return
        await interaction.response.defer()
        await decide(interaction, self.receipt_id, "approved", None)


class DenyModal(discord.ui.Modal, title="Deny receipt"):
    reason = discord.ui.TextInput(
        label="Reason (shown to the submitter)", required=False, max_length=300
    )

    def __init__(self, receipt_id: int):
        super().__init__()
        self.receipt_id = receipt_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await decide(interaction, self.receipt_id, "denied", str(self.reason) or None)


def decision_view(receipt_id: int, done: bool) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(DecisionButton("approve", receipt_id, disabled=done))
    view.add_item(DecisionButton("deny", receipt_id, disabled=done))
    return view


async def decide(interaction: discord.Interaction, receipt_id: int, status: str, note):
    actor = interaction.user.display_name
    if not db.claim_decision(receipt_id, status, actor, note):
        await interaction.followup.send("This receipt was already decided.", ephemeral=True)
        return
    try:
        await receipts.move_to(receipt_id, status)
    except nextcloud.NextcloudError as exc:
        log.exception("move failed for receipt %s", receipt_id)
        db.update(receipt_id, status="pending", decided_by=None, decided_at=None, decision_note=None)
        await interaction.followup.send(f"Could not move the files in Nextcloud: {exc}", ephemeral=True)
        return

    row = db.get(receipt_id)
    await interaction.message.edit(embed=build_embed(row), view=decision_view(receipt_id, done=True))
    await notify_submitter(interaction.client, row)


async def notify_submitter(client: discord.Client, row) -> None:
    if not row["submitter_id"].isdigit():
        return  # not logged in with Discord, nobody to DM
    verb = "approved" if row["status"] == "approved" else "denied"
    text = (
        f"Your receipt #{row['id']} ({row['description'][:100]}, "
        f"{config.CURRENCY}{row['amount']}) was {verb} by {row['decided_by']}."
    )
    if row["decision_note"]:
        text += f"\nReason: {row['decision_note']}"
    try:
        user = await client.fetch_user(int(row["submitter_id"]))
        await user.send(text)
    except (discord.HTTPException, ValueError):
        log.info("could not DM submitter of receipt %s", row["id"])


class TreasuryBot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())

    async def setup_hook(self):
        self.add_dynamic_items(DecisionButton)

    async def on_ready(self):
        log.info("Discord bot logged in as %s", self.user)
        for row in db.unposted():
            await self.post_receipt(row["id"], None, None)

    async def member(self, user_id: int) -> discord.Member | None:
        """The member in the configured server, or None if they are not in it."""
        guild = self.get_guild(config.DISCORD_GUILD_ID) or await self.fetch_guild(
            config.DISCORD_GUILD_ID
        )
        try:
            return await guild.fetch_member(user_id)
        except discord.NotFound:
            return None

    async def post_receipt(self, receipt_id: int, receipt_bytes, receipt_name) -> None:
        row = db.get(receipt_id)
        try:
            channel = self.get_channel(config.DISCORD_CHANNEL_ID) or await self.fetch_channel(
                config.DISCORD_CHANNEL_ID
            )
            files = []
            if receipt_bytes and len(receipt_bytes) <= DISCORD_FILE_LIMIT:
                files.append(discord.File(io.BytesIO(receipt_bytes), filename=receipt_name))
            message = await channel.send(
                embed=build_embed(row), view=decision_view(receipt_id, done=False), files=files
            )
            db.update(receipt_id, discord_message_id=str(message.id))
        except discord.HTTPException:
            # Left unposted; on_ready retries it after the next restart.
            log.exception("could not post receipt %s to Discord", receipt_id)


bot = TreasuryBot()
