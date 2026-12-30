"""GDELT 2.0: the two feeds we use, and the facts every other module relies on.

Every 15 minutes GDELT publishes, for the whole world:

  feed     file                                  one row is...                         columns
  events   YYYYMMDDHHMMSS.export.CSV.zip         an event: who did what to whom, where    61
  gkg      YYYYMMDDHHMMSS.gkg.csv.zip            a news article: title, themes, people,   27
                                                 organisations, places, tone

Both are tab-separated, no header row, no quoting (a line is split on TAB, nothing else).
Docs: GDELT Event Codebook V2.0 and GKG Codebook V2.1 (https://www.gdeltproject.org/data.html).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

BASE_URL = "https://data.gdeltproject.org/gdeltv2/"

# The 61 columns of an EVENTS row, in file order.
EVENT_COLUMNS: list[str] = [
    "GlobalEventID", "Day", "MonthYear", "Year", "FractionDate",
    "Actor1Code", "Actor1Name", "Actor1CountryCode", "Actor1KnownGroupCode", "Actor1EthnicCode",
    "Actor1Religion1Code", "Actor1Religion2Code", "Actor1Type1Code", "Actor1Type2Code", "Actor1Type3Code",
    "Actor2Code", "Actor2Name", "Actor2CountryCode", "Actor2KnownGroupCode", "Actor2EthnicCode",
    "Actor2Religion1Code", "Actor2Religion2Code", "Actor2Type1Code", "Actor2Type2Code", "Actor2Type3Code",
    "IsRootEvent", "EventCode", "EventBaseCode", "EventRootCode", "QuadClass",
    "GoldsteinScale", "NumMentions", "NumSources", "NumArticles", "AvgTone",
    "Actor1Geo_Type", "Actor1Geo_FullName", "Actor1Geo_CountryCode", "Actor1Geo_ADM1Code", "Actor1Geo_ADM2Code",
    "Actor1Geo_Lat", "Actor1Geo_Long", "Actor1Geo_FeatureID",
    "Actor2Geo_Type", "Actor2Geo_FullName", "Actor2Geo_CountryCode", "Actor2Geo_ADM1Code", "Actor2Geo_ADM2Code",
    "Actor2Geo_Lat", "Actor2Geo_Long", "Actor2Geo_FeatureID",
    "ActionGeo_Type", "ActionGeo_FullName", "ActionGeo_CountryCode", "ActionGeo_ADM1Code", "ActionGeo_ADM2Code",
    "ActionGeo_Lat", "ActionGeo_Long", "ActionGeo_FeatureID",
    "DATEADDED", "SOURCEURL",
]

# The 27 columns of a GKG (Global Knowledge Graph) row, in file order.
GKG_COLUMNS: list[str] = [
    "GKGRECORDID", "V21DATE", "V2SourceCollectionIdentifier", "V2SourceCommonName", "V2DocumentIdentifier",
    "V1Counts", "V21Counts", "V1Themes", "V2EnhancedThemes", "V1Locations",
    "V2EnhancedLocations", "V1Persons", "V2EnhancedPersons", "V1Organizations", "V2EnhancedOrganizations",
    "V15Tone", "V21EnhancedDates", "V2GCAM", "V21SharingImage", "V21RelatedImages",
    "V21SocialImageEmbeds", "V21SocialVideoEmbeds", "V21Quotations", "V21AllNames", "V21Amounts",
    "V21TranslationInfo", "V2ExtrasXML",
]

# GKG columns we keep in the committed sample. The others are emptied (not removed!) to keep the
# repo small: the file still has 27 columns, so bronze and the schema checks see the real shape.
GKG_KEEP = {"GKGRECORDID", "V21DATE", "V2SourceCollectionIdentifier", "V2SourceCommonName", "V2DocumentIdentifier",
            "V1Themes", "V1Locations", "V1Persons", "V1Organizations", "V15Tone", "V2ExtrasXML"}


@dataclass(frozen=True)
class Feed:
    name: str                 # events | gkg   (also the bronze table name: bronze.events, bronze.gkg)
    suffix: str               # end of the file name on the GDELT server
    columns: list[str]        # the raw columns, in file order


FEEDS: dict[str, Feed] = {
    "events": Feed("events", ".export.CSV.zip", EVENT_COLUMNS),
    "gkg": Feed("gkg", ".gkg.csv.zip", GKG_COLUMNS),
}
assert len(EVENT_COLUMNS) == 61 and len(GKG_COLUMNS) == 27


def feed_of(file_name: str) -> Feed:
    """Which feed a file belongs to, from its name."""
    for feed in FEEDS.values():
        if file_name.endswith(feed.suffix):
            return feed
    raise ValueError(f"not a GDELT file name: {file_name}")


def file_url(ts: dt.datetime, feed: str = "events") -> str:
    """URL of the 15-minute file that starts at `ts` (UTC, minutes 00/15/30/45)."""
    return f"{BASE_URL}{ts:%Y%m%d%H%M%S}{FEEDS[feed].suffix}"


def recent_timestamps(count: int, lag_minutes: int = 60, now: dt.datetime | None = None) -> list[dt.datetime]:
    """The last `count` 15-minute slots, ending `lag_minutes` ago.

    We step back by a lag instead of trusting lastupdate.txt, which sometimes names
    a file that is not published yet.
    """
    now = now or dt.datetime.now(dt.UTC).replace(tzinfo=None)
    end = now - dt.timedelta(minutes=lag_minutes)
    end = end.replace(minute=end.minute - end.minute % 15, second=0, microsecond=0)
    return [end - dt.timedelta(minutes=15 * i) for i in range(count)][::-1]
