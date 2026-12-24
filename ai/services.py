"""The chatbot: one call to Gemini with the 3 tools (plan.md 3.11).

Flow: message + short history -> Gemini decides which tool to call -> the SDK runs our Python tool ->
Gemini writes a short reply from the tool results -> we return {reply, products}.
"""
import logging
from functools import lru_cache

from django.conf import settings
from google import genai
from google.genai import types

from .tools import build_tools

logger = logging.getLogger(__name__)

UNAVAILABLE = "Sorry, the assistant is not available right now."
MAX_TOOL_CALLS = 4

SYSTEM_INSTRUCTION = """You are the shop assistant of an online marketplace in Bangladesh. Prices are in taka (৳).
You help with three things only:
1. Suggest products: call search_products, then suggest up to 5 of the returned products with one short reason each.
   The shop sells new and used (second-hand) items: say clearly when a product is used, with its grade.
   If the user asks for second-hand or new only, pass condition "used" or "new".
2. Explain a seller's reviews: call get_seller_reviews, then give the average rating, the number of reviews,
   and what buyers liked and disliked.
3. Suggest a price to a seller: call get_price_range, then give the range and one suggested price.
   For a used item, pass condition "used" so it is compared with other second-hand items.
Rules:
- Only mention products, prices, ratings and stores returned by the tools. Never invent them.
- If a tool finds nothing, say so and suggest other words to try.
- Never ask for or repeat personal data (names, phone numbers, emails, addresses).
- Keep answers short: at most 5 sentences or a short list. Answer in the user's language (English or Bangla).
- For anything else, politely say you can only help with products, sellers and prices."""


class ChatUnavailable(Exception):
    """Gemini is turned off, not configured, or failed."""


def is_configured():
    return bool(settings.CHATBOT_ENABLED and settings.GEMINI_API_KEY and settings.GEMINI_MODEL)


@lru_cache(maxsize=1)
def _client():
    return genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=settings.GEMINI_TIMEOUT_SECONDS * 1000),  # milliseconds
    )


def _contents(message, history):
    contents = [
        types.Content(role=turn["role"], parts=[types.Part(text=turn["text"])])
        for turn in history
    ]
    contents.append(types.Content(role="user", parts=[types.Part(text=message)]))
    return contents


def chat(user, message, history):
    """Return (reply_text, product_ids). Raises ChatUnavailable."""
    if not is_configured():
        raise ChatUnavailable("Chatbot is disabled or GEMINI_API_KEY / GEMINI_MODEL is not set.")

    tools, found_product_ids = build_tools(user)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        tools=tools,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=MAX_TOOL_CALLS),
        temperature=0.3,
        max_output_tokens=800,
    )
    try:
        response = _client().models.generate_content(
            model=settings.GEMINI_MODEL, contents=_contents(message, history), config=config
        )
    except Exception as exc:  # network, quota, timeout, bad key ...
        logger.warning("Gemini request failed: %s", exc)
        raise ChatUnavailable(str(exc)) from exc

    reply = (response.text or "").strip()
    if not reply:
        raise ChatUnavailable("Gemini returned an empty reply.")
    return reply, found_product_ids[:5]
