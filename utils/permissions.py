"""Permission helpers for admin-only slash commands."""

from __future__ import annotations

import discord


async def ensure_owner(interaction: discord.Interaction, owner_ids: set[int]) -> bool:
    """Validate that the interacting user is an authorized owner."""
    if interaction.user.id in owner_ids:
        return True

    message = "Permission denied. This command is restricted to configured owners."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)
    return False
