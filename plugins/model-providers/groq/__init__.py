"""Groq provider profile."""
from providers import register_provider
from providers.base import ProviderProfile

groq = ProviderProfile(
    name="groq",
    aliases=("groqcloud", "groq-cloud"),
    display_name="Groq",
    description="Groq Cloud — ultra-fast LPU inference",
    signup_url="https://console.groq.com/keys",
    env_vars=("GROQ_API_KEY",),
    base_url="https://api.groq.com/openai/v1",
    auth_type="api_key",
    default_aux_model="qwen/qwen3.8-27b",
    fallback_models=("qwen/qwen3.8-27b", "openai/gpt-oss-20b"),
)

register_provider(groq)
