"""Slash command for deploying a new workspace."""

from __future__ import annotations

import discord
from discord import app_commands

from utils.command_helpers import authorize, deployment_embed, send_workspace_dm
from utils.helpers import parse_duration
from utils.services import BotServices


def register(tree: app_commands.CommandTree, services: BotServices) -> None:
    """Register the deploy command."""

    @tree.command(name="deploy", description="Create a workspace for a trusted user.")
    @app_commands.describe(
        user="The Discord user who should receive a workspace",
        duration="Duration: 30m, 2h, 1d, or NO for no limit"
    )
    async def deploy(
        interaction: discord.Interaction,
        user: discord.User,
        duration: str = "NO"
    ) -> None:
        if not await authorize(interaction, services):
            return

        services.command_logger.info(
            "admin=%s command=deploy target=%s",
            interaction.user.id,
            user.id,
        )
        await interaction.response.defer(ephemeral=True, thinking=True)

        existing = await services.session_manager.get_session(user.id)
        created_new = existing is None

        try:
            deployment = await services.session_manager.create_session(
                user.id, 
                str(user),
                parse_duration(duration) if duration.strip().lower() != "no" else None
            )
        except ValueError as exc:
            await interaction.followup.send(
                f"Invalid duration format. Expected e.g. 30m, 2h, 1d, or NO, got **{duration}**.",
                ephemeral=True,
            )
            return
        except Exception as exc:
            services.deploy_logger.exception("Deploy failed for user_id=%s", user.id)
            await interaction.followup.send(
                f"Failed to deploy workspace for {user.mention}: {exc}",
                ephemeral=True,
            )
            return

        dm_status = "User DM sent successfully."
        try:
            await send_workspace_dm(
                user,
                deployment,
                "A TreeMC workspace has been provisioned for you.",
            )
        except discord.HTTPException:
            dm_status = "Workspace created, but the user could not be DMed."

        title = "Workspace Created" if created_new else "Existing Workspace Returned"
        embed = deployment_embed(title, deployment, include_url=False)
        embed.add_field(name="DM Status", value=dm_status, inline=False)
        await interaction.followup.send(embed=embed, ephemeral=True)
