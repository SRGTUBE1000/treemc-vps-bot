"""Slash command for restarting an SSHX session."""

from __future__ import annotations

import discord
from discord import app_commands

from session_manager import InstanceSelectionError
from utils.command_helpers import authorize, deployment_embed, send_workspace_dm
from utils.services import BotServices


def register(tree: app_commands.CommandTree, services: BotServices) -> None:
    """Register the restart command."""

    @tree.command(name="restart", description="Restart SSHX for an existing workspace.")
    @app_commands.describe(
        user="The Discord user whose workspace should be restarted",
        instance="Optional instance name when the user has multiple workspaces",
    )
    async def restart(
        interaction: discord.Interaction,
        user: discord.User,
        instance: str | None = None,
    ) -> None:
        if not await authorize(interaction, services):
            return

        services.command_logger.info(
            "admin=%s command=restart target=%s",
            interaction.user.id,
            user.id,
        )
        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            deployment = await services.session_manager.restart_session(user.id, instance)
        except InstanceSelectionError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        if deployment is None:
            await interaction.followup.send(
                f"No workspace exists for {user.mention}.",
                ephemeral=True,
            )
            return

        dm_status = "User DM sent successfully."
        try:
            await send_workspace_dm(
                user,
                deployment,
                "Your TreeMC workspace has been restarted with a new SSHX session.",
            )
        except discord.HTTPException:
            dm_status = "Workspace restarted, but the user could not be DMed."

        embed = deployment_embed("Workspace Restarted", deployment, include_url=False)
        embed.add_field(name="DM Status", value=dm_status, inline=False)
        await interaction.followup.send(embed=embed, ephemeral=True)
