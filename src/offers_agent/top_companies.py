"""Companies "not to be turned down" (owner's request, 2026-12-02).

Fast-growing product companies whose offer is worth considering even as a full-time job.
For them the workload rule (part time only, unstated workload cut) does not apply; every
other criterion does: B2B, technology fit, remote or Poznań hybrid, rate, level, language.

The list was proposed by Claude and accepted by the owner; edit it here. Names are matched
on the normalized company key used by deduplication (lower case, ASCII, legal forms such
as "Sp. z o.o." / "Ltd" removed): an offer matches when its company key equals an alias or
starts with "<alias> " (e.g. "revolut technologies"). Aliases that are ordinary words
start with "=" and match only exactly, so "Wise Solutions" is not Wise.
"""

from offers_agent.dedup import company_key

# Display name -> aliases (already in the normalized form of `company_key`).
TOP_COMPANIES: dict[str, tuple[str, ...]] = {
    # AI products and labs
    "ElevenLabs": ("elevenlabs", "eleven labs"),
    "Anthropic": ("anthropic",),
    "OpenAI": ("openai",),
    "Mistral AI": ("mistral ai", "mistralai"),
    "Hugging Face": ("hugging face", "huggingface"),
    "DeepL": ("deepl",),
    "Synthesia": ("synthesia",),
    "Cohere": ("=cohere",),
    "Perplexity": ("=perplexity", "perplexity ai"),
    "Lovable": ("lovable",),
    "n8n": ("n8n",),
    "Cursor (Anysphere)": ("anysphere", "=cursor"),
    "Runway": ("=runway", "runwayml"),
    "Black Forest Labs": ("black forest labs",),
    "Nomagic": ("nomagic",),
    # Fintech
    "Revolut": ("revolut",),
    "Wise": ("=wise", "transferwise"),
    "Stripe": ("=stripe",),
    "Klarna": ("klarna",),
    "Monzo": ("monzo",),
    "N26": ("n26",),
    "Adyen": ("adyen",),
    # Developer tools and SaaS
    "JetBrains": ("jetbrains",),
    "Vercel": ("vercel",),
    "Supabase": ("supabase",),
    "GitLab": ("gitlab",),
    "Datadog": ("datadog",),
    "Cloudflare": ("cloudflare",),
    "Figma": ("figma",),
    "Notion": ("=notion", "notion labs"),
    "Miro": ("=miro", "realtimeboard"),
    "Canva": ("canva",),
    "Spotify": ("spotify",),
    "Bolt": ("=bolt", "bolt technology", "bolt operations"),
    # Polish scale-ups
    "Docplanner (ZnanyLekarz)": ("docplanner", "znanylekarz"),
    "Booksy": ("booksy",),
    "Brainly": ("brainly",),
    "Spacelift": ("spacelift",),
    "Infermedica": ("infermedica",),
    "Synerise": ("synerise",),
    "LiveChat (Text)": ("livechat", "=text"),
}

_EXACT = {a.lstrip("="): n for n, aliases in TOP_COMPANIES.items() for a in aliases}
_PREFIX = {
    a: n for n, aliases in TOP_COMPANIES.items() for a in aliases if not a.startswith("=")
}


def top_company(company: str) -> str | None:
    """Display name of the top company the offer comes from, else None."""
    key = company_key(company or "")
    if not key:
        return None
    if key in _EXACT:
        return _EXACT[key]
    for alias, name in _PREFIX.items():
        if key.startswith(alias + " "):
            return name
    return None
