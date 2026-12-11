"""Database tables.

Times are stored as UTC epoch seconds (int) everywhere.
"""

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[object] = mapped_column(JSON)


class Source(Base):
    """A user supplied EPG source (XMLTV URL or a file in the data volume)."""

    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    kind: Mapped[str] = mapped_column(String, default="url")  # url | file
    location: Mapped[str] = mapped_column(Text)  # URL or path
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)  # lower = preferred (default rank)
    refresh_hours: Mapped[float] = mapped_column(Float, default=12)
    stale_after_hours: Mapped[float] = mapped_column(Float, default=48)
    time_offset_minutes: Mapped[int] = mapped_column(Integer, default=0)
    user_agent: Mapped[str | None] = mapped_column(String, nullable=True)
    # The Dispatcharr EPG source this one came from (or has the same URL as), and the URL
    # Dispatcharr had when the user last accepted it: a different one there means it changed.
    dispatcharr_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dispatcharr_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    dispatcharr_unlinked: Mapped[bool] = mapped_column(Boolean, default=False)  # the user unlinked it

    status: Mapped[str] = mapped_column(String, default="new")  # new | ok | error | fetching
    last_attempt_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_success_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The current outage: when downloads started failing, and how many have failed in a row.
    failing_since: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    # Alerts sent about the current outage: down_at, guide_at, last_sent, acknowledged.
    alert: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    channel_count: Mapped[int] = mapped_column(Integer, default=0)
    programme_count: Mapped[int] = mapped_column(Integer, default=0)
    data_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # What the last load was made from, so an unchanged source can skip downloading and reading:
    # url, etag, last_modified, hash, offset, loaded_until (end of the guide window), changed_at.
    fetch_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    channels: Mapped[list["SourceChannel"]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )


class SourceChannel(Base):
    """A channel listed in a source (every channel, even unmapped ones, for the mapping UI)."""

    __tablename__ = "source_channels"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    xmltv_id: Mapped[str] = mapped_column(String)
    names: Mapped[list] = mapped_column(JSON, default=list)
    icon: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[Source] = relationship(back_populates="channels")
    __table_args__ = (UniqueConstraint("source_id", "xmltv_id"),)


class SourceProgramme(Base):
    """Normalized programme from a source, kept only for mapped channels."""

    __tablename__ = "source_programmes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    xmltv_id: Mapped[str] = mapped_column(String)
    start: Mapped[int] = mapped_column(Integer)
    stop: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)  # normalized fields, see sources/xmltv_parser.py
    __table_args__ = (Index("ix_srcprog_lookup", "source_id", "xmltv_id", "start"),)


class OutputChannel(Base):
    """A Dispatcharr channel known to the app. `selected` ones get guide data."""

    __tablename__ = "output_channels"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dispatcharr_id: Mapped[int] = mapped_column(Integer, unique=True)
    uuid: Mapped[str | None] = mapped_column(String, nullable=True)
    name: Mapped[str] = mapped_column(String)
    number: Mapped[float | None] = mapped_column(Float, nullable=True)
    group_name: Mapped[str | None] = mapped_column(String, nullable=True)
    # Names of the Dispatcharr channel profiles it's enabled in, for the Guide page's filter; None
    # until a sync has read them.
    profiles: Mapped[list | None] = mapped_column(JSON, nullable=True)
    tvg_id: Mapped[str | None] = mapped_column(String, nullable=True)
    epg_data_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)
    present: Mapped[bool] = mapped_column(Boolean, default=True)  # still exists in Dispatcharr
    # The guide entry Dispatcharr had assigned (not ours): {"tvg_id", "name", "source_url", "source_name"}.
    # Auto-mapping starts from it, and it is kept after auto-assign points the channel at this app.
    epg_hint: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    mapping_edited: Mapped[bool] = mapped_column(Boolean, default=False)  # user changed the mappings by hand
    ignored: Mapped[str | None] = mapped_column(String, nullable=True)  # why it's left out; see ignore.py
    # The logo the guide gives it (see logos.py): None = automatic (its best-ranked source with one),
    # or {"kind": "source", "source_id", "xmltv_id"} | {"kind": "upload", "file"} | {"kind": "url",
    # "url"} | {"kind": "iptv", "url"} | {"kind": "none"}.
    logo: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # The logo Dispatcharr itself has on the channel (its Logo id), shown beside ours for comparison.
    dispatcharr_logo_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mappings: Mapped[list["ChannelMapping"]] = relationship(
        back_populates="channel",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ChannelMapping.rank",
    )

    @property
    def output_id(self) -> str:
        """Stable XMLTV channel id written to the output file."""
        return f"epgagg.{self.dispatcharr_id}"


class ChannelMapping(Base):
    """Links an output channel to a source channel. Lower rank = preferred."""

    __tablename__ = "channel_mappings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("output_channels.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    xmltv_id: Mapped[str] = mapped_column(String)
    rank: Mapped[int] = mapped_column(Integer, default=0)
    auto: Mapped[bool] = mapped_column(Boolean, default=False)  # created by auto-mapping
    channel: Mapped[OutputChannel] = relationship(back_populates="mappings")
    __table_args__ = (UniqueConstraint("channel_id", "source_id", "xmltv_id"),)


class OutputProgramme(Base):
    """The merged result of the last build (feeds the guide page)."""

    __tablename__ = "output_programmes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("output_channels.id", ondelete="CASCADE"))
    start: Mapped[int] = mapped_column(Integer)
    stop: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (Index("ix_outprog_lookup", "channel_id", "start"),)


class TbaAiring(Base):
    """A "Teams TBA" listing from a recent build, kept for a week so that later encores of the same
    game can be filled in after the first airing has left the guide (see sportsdata/encores.py)."""

    __tablename__ = "tba_airings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("output_channels.id", ondelete="CASCADE"))
    start: Mapped[int] = mapped_column(Integer)
    stop: Mapped[int] = mapped_column(Integer)
    wording: Mapped[str] = mapped_column(Text)  # the listing's own title and subtitle, normalized
    desc: Mapped[str] = mapped_column(Text, default="")  # its description, normalized
    event: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # the ESPN game, if it was filled
    __table_args__ = (Index("ix_tba_airings_lookup", "channel_id", "start"),)


class BuildRun(Base):
    __tablename__ = "build_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[int] = mapped_column(Integer)
    finished_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String, default="running")  # running | ok | error
    channels: Mapped[int] = mapped_column(Integer, default=0)
    programmes: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    # What ESPN and TMDB filled in: {"tba", "college", "replays", "tmdb"}, None for one turned off.
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TmdbTitle(Base):
    """A title the last builds looked up on TMDB, for the TMDB page (see metadata/enrich.py).
    `pin` is the user's fix: {"id": 1399, "media": "tv"} for a different match, {"none": true}
    for "don't match"; it wins over the search and outlives the cache."""

    __tablename__ = "tmdb_titles"
    key: Mapped[str] = mapped_column(String, primary_key=True)  # "tv|greys anatomy", "movie|halloween|1978"
    title: Mapped[str] = mapped_column(String)  # as listed
    media: Mapped[str] = mapped_column(String)  # tv | movie
    status: Mapped[str] = mapped_column(String, default="not_found")  # matched | not_found | skipped | error | pending (fix undone)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tmdb_name: Mapped[str | None] = mapped_column(String, nullable=True)
    tmdb_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    poster: Mapped[str | None] = mapped_column(String, nullable=True)  # TMDB image path
    pin: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    listings: Mapped[int] = mapped_column(Integer, default=0)
    types: Mapped[list] = mapped_column(JSON, default=list)
    seen_at: Mapped[int] = mapped_column(Integer, default=0)
