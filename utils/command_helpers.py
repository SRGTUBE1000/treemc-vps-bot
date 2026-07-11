"""Shared Discord command helpers."""

from __future__ import annotations

import discord

from models.deployment import DeploymentRecord
from utils.helpers import format_expiration
from utils.permissions import ensure_owner
from utils.services import BotServices


async def authorize(interaction: discord.Interaction, services: BotServices) -> bool:
    """Ensure the invoking user is an owner."""
    return await ensure_owner(interaction, services.config.owner_ids)


def deployment_embed(
    title: str,
    deployment: DeploymentRecord,
    *,
    include_url: bool = False,
) -> discord.Embed:
    """Build an admin-facing embed for a deployment."""
    embed = discord.Embed(title=title, color=discord.Color.blurple())
    embed.add_field(name="Discord User", value=deployment.username, inline=False)
    embed.add_field(name="Instance", value=deployment.instance_name, inline=True)
    embed.add_field(name="Status", value=deployment.status, inline=True)
    embed.add_field(name="PID", value=str(deployment.pid or "N/A"), inline=True)
    embed.add_field(name="Created", value=deployment.created_at, inline=False)
    embed.add_field(
        name="Expires",
        value=format_expiration(deployment.expires_at),
        inline=False,
    )
    embed.add_field(name="Workspace", value=deployment.workspace_path, inline=False)
    if include_url:
        embed.add_field(name="SSHX URL", value=deployment.sshx_url or "Unavailable", inline=False)
    return embed


async def send_workspace_dm(
    user: discord.abc.User,
    deployment: DeploymentRecord,
    reason: str,
) -> None:
    """Send connection details to the target Discord user."""
    embed = discord.Embed(
        title="TreeMC Workspace Ready",
        description=reason,
        color=discord.Color.green(),
    )
    embed.add_field(name="SSHX URL", value=deployment.sshx_url or "Unavailable", inline=False)
    embed.add_field(
        name="Expiration",
        value=format_expiration(deployment.expires_at),
        inline=False,
    )
    embed.add_field(name="Instance", value=deployment.instance_name, inline=False)
    embed.add_field(
        name="Help",
        value=(
            "Your workspace starts in your own `sessions/<USER_ID>/<INSTANCE>/home` directory. "
            "Use the provided SSHX link to access it, and expect the session to be "
            "removed automatically after expiration."
        ),
        inline=False,
    )
    await user.send(embed=embed)
