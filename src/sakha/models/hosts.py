"""Which host each provider's requests go to, taken from the adapters' own addresses."""

from urllib.parse import urlsplit

from sakha.core.models import Provider
from sakha.models.anthropic import URL as ANTHROPIC_URL
from sakha.models.gemini import BASE_URL as GEMINI_URL
from sakha.models.openai_compatible import ENDPOINTS


def provider_host(provider: Provider) -> str:
    """The host name requests for this provider are sent to."""
    match provider:
        case Provider.ANTHROPIC:
            url = ANTHROPIC_URL
        case Provider.GEMINI:
            url = GEMINI_URL
        case _:
            url = ENDPOINTS[provider].base_url
    return urlsplit(url).hostname or ""
