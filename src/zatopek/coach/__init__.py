"""The built-in coach: chat with any model provider, with a short list of allowed actions."""
from .agent import Coach
from .models import ModelError, build, settings

__all__ = ["Coach", "ModelError", "build", "settings"]
