"""A second look at the borders by an AI service (API-37). Off until its key is set.

base.py      what is asked, and the one interface
services.py  Claude, OpenAI and Gemini
looking.py   the picture that is sent, and the check of the answer
"""

from app.second_look.base import AiService, Reply, ServiceDown
from app.second_look.services import Claude, Gemini, OpenAi
from app.settings import Settings

__all__ = ["AiService", "Reply", "ServiceDown", "service_from"]

SERVICES = {"claude": Claude, "openai": OpenAi, "gemini": Gemini}


def service_from(settings: Settings) -> AiService | None:
    """The one the operator chose, or None."""
    if not settings.AI_SERVICE or settings.AI_API_KEY is None:
        return None
    service = SERVICES[settings.AI_SERVICE]
    return service(settings.AI_API_KEY.get_secret_value(), settings.AI_MODEL or service.usual)
