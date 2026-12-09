from offers_agent.sources.base import Source
from offers_agent.sources.czyjesteldorado import CzyJestEldorado
from offers_agent.sources.email_alerts import EMAIL_SOURCES, Mailbox
from offers_agent.sources.justjoin import JustJoin
from offers_agent.sources.nofluffjobs import NoFluffJobs
from offers_agent.sources.solidjobs import SolidJobs

# Boards fetched directly over HTTP.
ALL_SOURCES: dict[str, type[Source]] = {
    cls.name: cls for cls in (JustJoin, NoFluffJobs, SolidJobs, CzyJestEldorado)
}


def source_names(settings) -> list[str]:
    """Every source the agent polls with these settings (e-mail ones need Gmail access)."""
    names = list(ALL_SOURCES)
    if settings.email_alerts_enabled:
        names += list(EMAIL_SOURCES)
    return names


def build_sources(names, settings, client, conn) -> list[Source]:
    mailbox = (
        Mailbox(settings.gmail_address, settings.gmail_app_password)
        if settings.email_alerts_enabled else None
    )
    sources: list[Source] = []
    for name in names:
        if name in ALL_SOURCES:
            sources.append(ALL_SOURCES[name](client))
        elif mailbox is not None:
            sources.append(EMAIL_SOURCES[name](client, mailbox, conn))
    return sources


__all__ = ["ALL_SOURCES", "EMAIL_SOURCES", "Source", "build_sources", "source_names"]
