"""Slash command for deleting a workspace."""

from __future__ import annotations

import discord
from discord import app_commands

from session_manager import InstanceSelectionError
from utils.command_helpers import authorize
from utils.services import BotServices


def register(tree: app_commands.CommandTree, services: BotServices) -> None:
    """Register the delete command."""

    @tree.command(name="delete", description="Delete a workspace and its records.")
    @app_commands.describe(
        user="The Discord user whose workspace should be deleted",
        instance="Optional instance name when the user has multiple workspaces",
    )
    async def delete(
        interaction: discord.Interaction,
        user: discord.User,
        instance: str | None = None,
    ) -> None:
        if not await authorize(interaction, services):
            return

        services.command_logger.info(
            "admin=%s command=delete target=%s",
            interaction.user.id,
            user.id,
        )
        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            deleted = await services.session_manager.delete_session(user.id, instance)
        except InstanceSelectionError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        if not deleted:
            await interaction.followup.send(
                f"No workspace exists for {user.mention}.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            f"Deleted workspace, metadata, and database records for {user.mention}.",
            ephemeral=True,
        )
