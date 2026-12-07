"""Wikipedia REST lookups for general game-dev and physics terms the user asks about."""
import html
import os
import re
import sys
from urllib.parse import quote

import httpx

API = "https://en.wikipedia.org"
HEADERS = {"User-Agent": "mechanic-coach/0.1 (CS378A class project; Rasa chatbot)", "Accept": "application/json"}
TIMEOUT = 5.0

# Terms this bot already explains from the user's own numbers: not Wikipedia material.
_OWN_TOPIC = re.compile(
    r"apex|gravity scale|jump z|velocity|reach|airtime|horizontal|\barc\b|both values|setting|measure|calculat",
    re.I)
_PRONOUN = re.compile(r"^(this|that|it|these|those|mean|happening|going on)$", re.I)
_QUESTION = re.compile(
    r"^\s*(?:what(?:'s|\s+is|\s+are)|whats|define|tell me about|explain)\s+(?:a\s+|an\s+|the\s+)?"
    r"(?P<term>[^?!.]{2,60}?)\s*[?.!]*\s*$", re.I)


def concept_term(question):
    """The term in 'what is coyote time?', or None when it is not a general concept question."""
    match = _QUESTION.match(question)
    if not match:
        return None
    term = match["term"].strip()
    if (_OWN_TOPIC.search(term) or _PRONOUN.match(term) or len(term.split()) > 5
            or re.match(r"(why|how|when|if|whether)\b", term, re.I)):
        return None
    return term


# A Wikipedia hit only counts as a game-development concept when its summary touches games, motion or the
# computing around them; "full moon" or "pizza" stay out. Broad on purpose: a wrong yes is harmless, a wrong no hides a real term.
_GAMEDEV = re.compile(
    r"\b(?:games?|gaming|gameplay|video|players?|characters?|enemy|enemies|bosses|boss|levels?|engines?|unreal|unity|"
    r"animations?|animated|physics|physical|motion|velocity|speed|accelerat\w*|gravity|forces?|collisions?|"
    r"graphics|render\w*|frames?|sprites?|3d|2d|simulations?|software|program\w*|algorithms?|computers?|"
    r"interactive|computation\w*|jump\w*|platform\w*|ledge|combat|fight\w*|weapons?|hit\w*|controllers?|input|latency|damage|health|difficulty|design\w*|mechanics?)\b", re.I)


def is_gamedev(page):
    """True when a Wikipedia page plausibly describes something a game developer would ask about."""
    return bool(page and _GAMEDEV.search(f"{page.get('title', '')} {page.get('extract', '')}"))


def shorten(text, sentences=2, limit=450):
    """First sentences of a summary, cut at a word boundary."""
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text.strip())
    short = " ".join(parts[:sentences])
    if len(short) > limit:
        short = short[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return short


def _words(text):
    return [word for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) >= 3]


async def _summary(http, title):
    title = title.strip()
    title = (title[:1].upper() + title[1:]).replace(" ", "_")    # Wikipedia titles start upper-case
    response = await http.get(f"{API}/api/rest_v1/page/summary/{quote(title, safe='')}")
    if response.status_code != 200:
        return None
    data = response.json()
    if data.get("type") != "standard" or not data.get("extract"):
        return None
    page = (data.get("content_urls") or {}).get("desktop", {}).get("page")
    return {"title": data.get("title", title), "extract": data["extract"],
            "url": page or f"{API}/wiki/{quote(title, safe='')}"}


def _plain(text):
    """Search excerpts arrive as HTML with highlight tags and entities."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", text or "")).split())


async def _search(http, term):
    """Full-text hits as (key, title, plain excerpt); the excerpt is the passage that matched the query."""
    response = await http.get(f"{API}/w/rest.php/v1/search/page", params={"q": term, "limit": 5})
    if response.status_code != 200:
        return []
    return [(hit["key"], hit.get("title") or hit["key"], _plain(hit.get("excerpt")))
            for hit in response.json().get("pages", []) if hit.get("key")]


async def lookup(term, transport=None):
    """{'title', 'extract', 'url'} for the best matching article, or None (offline, no match, network error).

    Nothing is trusted just because Wikipedia returned it: "coyote time" redirects to a general glossary
    and a plain search finds the animal. A page counts only if it mentions the term itself.
    """
    if os.getenv("MECHANIC_COACH_OFFLINE") == "1":
        return None
    wanted = set(_words(term))
    phrase = term.lower().strip()

    def relevant(page):
        return page and wanted <= set(_words(page["title"] + " " + page["extract"]))

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=TIMEOUT, follow_redirects=True, transport=transport) as http:
            page = await _summary(http, term)
            if relevant(page):
                return page
            # The article opens with something broader (a redirect into a glossary, say): use a search hit
            # whose matching passage literally contains the term, preferring that article's own summary.
            for key, title, excerpt in await _search(http, term):
                if phrase not in excerpt.lower():
                    continue
                page = await _summary(http, key)
                if relevant(page):
                    return page
                return {"title": title, "extract": excerpt, "url": f"{API}/wiki/{quote(key, safe='')}"}
    except (httpx.HTTPError, ValueError) as error:
        print(f"[mechanic-coach] Wikipedia lookup failed ({type(error).__name__}); skipping", file=sys.stderr, flush=True)
    return None
