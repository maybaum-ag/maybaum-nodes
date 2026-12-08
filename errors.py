# Error texts for the user: what went wrong, what to do, then the provider's own words.
import requests

KEY_NODES = {"fal": "fal API Key", "OpenRouter": "OpenRouter API Key"}
CREDITS = {"fal": "Top up your balance in the fal dashboard.", "OpenRouter": "Top up at openrouter.ai/settings/credits."}


def _action(provider, status):
    if status == 401:
        return f"{provider} rejected the API key. Check or replace it via «Manage keys» on the «{KEY_NODES[provider]}» node."
    if status == 402:
        return f"Not enough credit at {provider}. {CREDITS[provider]} Then run again."
    if status == 403:
        return f"{provider} refused access, often because the balance is used up or the key lacks rights. {CREDITS[provider]} Otherwise check the key."
    if status == 404:
        return f"{provider} does not offer this model or it is not reachable right now. Pick another model."
    if status == 413:
        return "The inputs are too large. Use shorter videos or smaller images and audio."
    if status == 422:
        return f"{provider} does not accept one of the inputs or options. Change what the details name."
    if status == 429:
        return f"Rate limit at {provider}. Wait a minute, then run again."
    if status >= 500:
        return f"{provider} has a problem on its side. Run again later or pick another model."
    return f"{provider} rejected the request. Check the inputs and options the details name."


def detail(res):
    """The provider's message from a JSON error body, otherwise the start of the body."""
    try:
        data = res.json()
    except ValueError:
        text = res.text.strip()
        # Gateways answer with an HTML page, which says nothing useful.
        return "no readable message" if not text or text.startswith("<") else text[:300]
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict) and error.get("message"):
        return error["message"]
    if isinstance(error, str):
        return error
    found = data.get("detail") if isinstance(data, dict) else None
    if isinstance(found, list):
        # fal validation errors: [{"loc": ["body", "duration"], "msg": "..."}]
        return "; ".join(f"{'.'.join(str(p) for p in d.get('loc', [])[1:]) or 'input'}: {d.get('msg', '')}" for d in found if isinstance(d, dict))
    if found:
        return str(found)
    if isinstance(data, dict) and data.get("message"):
        return data["message"]
    return res.text[:300].strip()


def http(provider, what, res):
    """RuntimeError for a failed HTTP response. what: e.g. "Video generation with 'model'"."""
    return RuntimeError(f"{what} failed. {_action(provider, res.status_code)}\nDetails from {provider} ({res.status_code}): {detail(res)}")


class Unreachable(RuntimeError):
    """Network error, no answer from the provider. Polling loops retry it."""


def unreachable(provider, what, e):
    return Unreachable(f"{what} failed: {provider} is not reachable ({type(e).__name__}). Check the internet connection, then run again.")


def send(provider, what, method, url, **kwargs):
    """requests.request with clear errors for the user."""
    try:
        res = requests.request(method, url, **kwargs)
    except requests.RequestException as e:
        raise unreachable(provider, what, e) from e
    if not res.ok:
        raise http(provider, what, res)
    return res
