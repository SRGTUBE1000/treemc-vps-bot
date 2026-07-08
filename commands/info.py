"""Slash command for showing deployment information."""

from __future__ import annotations

import discord
from discord import app_commands

from utils.command_helpers import authorize, deployment_embed
from utils.services import BotServices


def register(tree: app_commands.CommandTree, services: BotServices) -> None:
    """Register the info command."""

    @tree.command(name="info", description="Show detailed workspace information.")
    @app_commands.describe(user="The Discord user whose workspace should be inspected")
    async def info(interaction: discord.Interaction, user: discord.User) -> None:
        if not await authorize(interaction, services):
            return

        services.command_logger.info(
            "admin=%s command=info target=%s",
            interaction.user.id,
            user.id,
        )
        deployment = await services.session_manager.get_session(user.id)
        if deployment is None:
            await interaction.response.send_message(
                f"No workspace exists for {user.mention}.",
                ephemeral=True,
            )
            return

        embed = deployment_embed("Workspace Info", deployment, include_url=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)
