"""Slash command for stopping an active SSHX session."""

from __future__ import annotations

import discord
from discord import app_commands

from utils.command_helpers import authorize, deployment_embed
from utils.services import BotServices


def register(tree: app_commands.CommandTree, services: BotServices) -> None:
    """Register the stop command."""

    @tree.command(name="stop", description="Stop SSHX and keep the workspace.")
    @app_commands.describe(user="The Discord user whose workspace should be stopped")
    async def stop(interaction: discord.Interaction, user: discord.User) -> None:
        if not await authorize(interaction, services):
            return

        services.command_logger.info(
            "admin=%s command=stop target=%s",
            interaction.user.id,
            user.id,
        )
        await interaction.response.defer(ephemeral=True, thinking=True)

        deployment = await services.session_manager.stop_session(user.id)
        if deployment is None:
            await interaction.followup.send(
                f"No workspace exists for {user.mention}.",
                ephemeral=True,
            )
            return

        embed = deployment_embed("Workspace Stopped", deployment, include_url=False)
        await interaction.followup.send(embed=embed, ephemeral=True)
