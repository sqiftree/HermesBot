"""Brogateway (PaceRouter) provider profile.

Gateway OpenAI-compatible di https://brogateway.net/v1.
Format ID model resmi pakai prefix ``bro/`` (halaman Integrasi SDK di dashboard
PaceRouter). ID tanpa prefix juga didukung, tapi prefix adalah format yang
didokumentasikan.
"""
from providers import register_provider
from providers.base import ProviderProfile

brogateway = ProviderProfile(
    name="brogateway",
    aliases=("brogateway.net", "pacerouter"),
    display_name="Brogateway",
    description="Brogateway / PaceRouter, OpenAI-compatible AI gateway (prefix bro/)",
    signup_url="https://brogateway.net/login",
    env_vars=("BROGATEWAY_API_KEY",),
    base_url="https://brogateway.net/v1",
    auth_type="api_key",
    api_mode="chat_completions",
    static_models=(
        "bro/gemini-4-neon",
        "bro/gemini-4-argon",
        "bro/gemini-4-carbon",
        "bro/gemini-3.8-flash",
        "bro/grok-4.7",
        "bro/sensenova-flash-unrestricted",
    ),
    fallback_models=("bro/gemini-4-neon", "bro/grok-4.7"),
    default_aux_model="bro/gemini-4-neon",
)

register_provider(brogateway)
