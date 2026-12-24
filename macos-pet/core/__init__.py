"""Core domain, storage, AI provider, and reminder services for today-left macOS companion."""

from .ai_providers import AIProvider, AIService, get_provider
from .config import ConfigManager, detect_local_agents
from .reminder import ReminderService
from .store import TaskStore

__all__ = [
    "AIProvider",
    "AIService",
    "ConfigManager",
    "ReminderService",
    "TaskStore",
    "detect_local_agents",
    "get_provider",
]
