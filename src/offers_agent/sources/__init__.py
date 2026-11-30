from offers_agent.sources.base import Source
from offers_agent.sources.justjoin import JustJoin
from offers_agent.sources.nofluffjobs import NoFluffJobs
from offers_agent.sources.solidjobs import SolidJobs

ALL_SOURCES: dict[str, type[Source]] = {
    cls.name: cls for cls in (JustJoin, NoFluffJobs, SolidJobs)
}

__all__ = ["ALL_SOURCES", "Source"]
