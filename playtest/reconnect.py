"""BiFazla reconnect evidence. No player identifiers or free-form log data."""

from collections import defaultdict
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Build = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}$")]
ClientBuild = Annotated[str, StringConstraints(
    max_length=64, pattern=r"^(web|android|ios)-[0-9]+(?:\.[0-9]+){1,3}(?:-[0-9]+(?:\.[0-9]+)*)?$"
)]
Code = Literal["match_connection_lost", "player_disconnected", "reconnect_snapshot", "bid_rendered"]


class ReconnectSample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trace_id: UUID
    seat: Literal["A", "B"]
    revision: int = Field(strict=True, ge=1, le=2**53 - 1)
    phase: Literal["auction", "round_result", "game_over"]
    bid: int = Field(strict=True, ge=0, le=20)
    connected: int | None = Field(default=None, strict=True, ge=0, le=2)
    client_build: ClientBuild | None = None

    def check_source(self, code: Code) -> None:
        if code == "bid_rendered":
            if self.phase != "auction" or self.connected is not None or self.client_build is None:
                raise ValueError("Invalid client evidence")
        elif self.connected is None or self.client_build is not None:
            raise ValueError("Invalid server evidence")
        elif code == "player_disconnected" and (self.phase != "auction" or self.connected > 1):
            raise ValueError("Invalid disconnect")
        elif code == "reconnect_snapshot" and self.connected == 0:
            raise ValueError("Invalid return")


def assess_reconnect(events):
    # Source roles determine ordering. Delivery can be retried or out of order.
    by_code = {event["code"]: event for event in events}
    lost = by_code.get("player_disconnected")
    sent = by_code.get("reconnect_snapshot")
    shown = by_code.get("bid_rendered")
    if len(by_code) != len(events):
        return "conflict"
    if len({(e["build"], e["reconnect"]["seat"]) for e in events}) != 1:
        return "conflict"
    if not sent:
        return "no_return" if lost and not shown else "incomplete"
    if not lost:
        return "incomplete"
    before, snapshot = lost["reconnect"], sent["reconnect"]
    if snapshot["revision"] <= before["revision"] or sent["round"] < lost["round"]:
        return "conflict"
    if lost["round"] != sent["round"]:
        return "different_round"
    if snapshot["phase"] != "auction":
        return "phase_changed"
    if not shown:
        return "incomplete"
    display = shown["reconnect"]
    if shown["round"] != sent["round"] or display["revision"] != snapshot["revision"]:
        return "conflict"
    # The price may legitimately change while the player is away.
    return "matched" if display["bid"] == snapshot["bid"] else "mismatch"


def analyze_reconnects(events):
    """Input is limited by the caller to one project and one match, latest first."""
    groups = defaultdict(list)
    for event in events:
        sample = event.get("reconnect")
        if sample:
            groups[sample["trace_id"]].append(event)
    results = []
    for trace_id, group in groups.items():
        order = {"player_disconnected": 0, "reconnect_snapshot": 1, "bid_rendered": 2}
        ordered = sorted(group, key=lambda e: order[e["code"]])
        results.append({
            "trace_id": trace_id,
            "status": assess_reconnect(group),
            "evidence": [e["id"] for e in ordered],
        })
    return results
