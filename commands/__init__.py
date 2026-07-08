"""Slash command registration helpers."""

from . import delete, deploy, info, list as list_command, restart, start, stop


def register_commands(tree, services) -> None:
    """Register all slash commands onto the provided command tree."""
    deploy.register(tree, services)
    start.register(tree, services)
    stop.register(tree, services)
    restart.register(tree, services)
    delete.register(tree, services)
    info.register(tree, services)
    list_command.register(tree, services)
