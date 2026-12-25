"""Server-only LLM credential lookup. Never log or return the value."""
import os


def llm_api_key():
    return (os.getenv('JUJU_LLM_API_KEY') or os.getenv('OPENAI_API_KEY') or '').strip()
