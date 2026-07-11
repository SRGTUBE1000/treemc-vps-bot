"""Slash command for listing deployments."""

from __future__ import annotations

import discord
from discord import app_commands

from utils.command_helpers import authorize
from utils.helpers import format_expiration
from utils.services import BotServices


def register(tree: app_commands.CommandTree, services: BotServices) -> None:
    """Register the list command."""

    @tree.command(name="list", description="List every provisioned workspace.")
    async def list_deployments(interaction: discord.Interaction) -> None:
        if not await authorize(interaction, services):
            return

        services.command_logger.info(
            "admin=%s command=list",
            interaction.user.id,
        )
        deployments = await services.session_manager.list_sessions()
        if not deployments:
            await interaction.response.send_message(
                "No deployments exist yet.",
                ephemeral=True,
            )
            return

        lines = []
        for deployment in deployments:
            lines.append(
                "\n".join(
                    [
                        f"User: {deployment.username}",
                        f"Instance: {deployment.instance_name}",
                        f"Status: {deployment.status}",
                        f"Created: {deployment.created_at}",
                        f"Expires: {format_expiration(deployment.expires_at)}",
                        f"Workspace: {deployment.workspace_path}",
                    ]
                )
            )

        embed = discord.Embed(
            title="Workspace Deployments",
            description="\n\n".join(lines),
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
