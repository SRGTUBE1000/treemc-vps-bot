"""Entry point for the TreeMC Discord Workspace bot."""

from __future__ import annotations

import asyncio
import logging

import discord
from discord.ext import commands

from commands import register_commands
from config import AppConfig, load_config
from database import DatabaseManager
from session_manager import SessionManager
from utils.logger import configure_logging
from utils.services import BotServices


class TreeMCWorkspaceBot(commands.Bot):
    """Discord bot that provisions trusted-user workspaces."""

    def __init__(self, config: AppConfig) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(command_prefix="!", intents=intents)

        self.config = config
        self.loggers = configure_logging(config.log_path)
        self.database = DatabaseManager(config)
        self.session_manager = SessionManager(config, self.database)
        self.services = BotServices(
            config=config,
            database=self.database,
            session_manager=self.session_manager,
            command_logger=self.loggers["commands"],
            deploy_logger=self.loggers["deploy"],
        )
        self.cleanup_task: asyncio.Task[None] | None = None
        self._logger = logging.getLogger("treemc.bot")

    async def setup_hook(self) -> None:
        """Initialize persistent services and slash commands."""
        await self.database.initialize()
        await self.session_manager.reconcile_existing()
        register_commands(self.tree, self.services)
        await self.tree.sync()
        self.cleanup_task = asyncio.create_task(self._cleanup_loop())
        self._logger.info("Slash commands synced and cleanup loop started.")

    async def close(self) -> None:
        """Gracefully close background tasks before shutdown."""
        if self.cleanup_task is not None:
            self.cleanup_task.cancel()
            try:
                await self.cleanup_task
            except asyncio.CancelledError:
                pass
        await super().close()

    async def on_ready(self) -> None:
        """Log a readiness message once the bot is online."""
        self._logger.info("Logged in as %s (%s)", self.user, self.user.id if self.user else "?")

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        """Handle uncaught slash command errors."""
        self._logger.exception("Unhandled command error: %s", error)
        message = "An unexpected error occurred while processing the command."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    async def _cleanup_loop(self) -> None:
        """Continuously remove expired deployments."""
        while not self.is_closed():
            try:
                removed = await self.session_manager.cleanup_expired()
                if removed:
                    self._logger.info("Cleaned up expired user_ids=%s", removed)
            except Exception:
                self._logger.exception("Cleanup loop failed.")
            await asyncio.sleep(self.config.cleanup_interval)


def main() -> None:
    """Load configuration and start the bot."""
    config = load_config()
    if not config.token:
        raise RuntimeError(
            "Discord token is missing. Set DISCORD_TOKEN in the local .env file."
        )

    config.storage.mkdir(parents=True, exist_ok=True)
    config.log_path.mkdir(parents=True, exist_ok=True)
    bot = TreeMCWorkspaceBot(config)
    bot.run(config.token, log_handler=None)


if __name__ == "__main__":
    main()
