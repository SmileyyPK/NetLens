"""Sentences built from events and states, shared by the overview, the timeline and notifications."""

from __future__ import annotations

from typing import Callable, Optional

from .. import fmt, theme
from ..engine.history import Event
from ..i18n import t


def kind_name(kind: str) -> str:
    return t(f"kind.{kind}")


def problem_name(kind: str) -> str:
    return t(f"problem.{kind}")


def event_color(event: Event) -> str:
    if event.kind == "problem":
        return theme.PROBLEM.get(event.subject, theme.RED)
    return {"new_device": theme.KIND["phone"], "network": theme.BACKUP, "speed": theme.DOWN}.get(event.kind, theme.DIM)


def problem_details(loss: Optional[float], latency: Optional[float]) -> str:
    parts = []
    if loss:
        parts.append(t("problem.worst_loss", loss=f"{loss:.0f}"))
    if latency:
        parts.append(t("problem.worst_latency", ms=f"{latency:.0f}"))
    return " · ".join(parts)


def describe_event(event: Event, label_of: Optional[Callable[[str], str]] = None) -> str:
    """One line for the event log and notifications."""
    d = event.detail
    if event.kind == "problem":
        start, end = d.get("start") or event.ts, d.get("end") or event.ts
        text = t("event.problem", what=problem_name(event.subject), duration=fmt.duration(max(1, end - start)),
                 when=fmt.clock(start))
        extra = problem_details(d.get("loss"), d.get("latency"))
        devices = d.get("devices") or []
        if devices:
            extra = " · ".join(x for x in (extra, t("event.devices_online", count=len(devices))) if x)
        return f"{text} — {extra}" if extra else text
    if event.kind == "new_device":
        vendor = d.get("vendor") or ""
        where = " · ".join(x for x in (d.get("ip"), vendor) if x)
        return t("event.new_device", name=event.subject, where=where)
    if event.kind == "network":
        return t("event.network", cidr=event.subject, gateway=d.get("gateway") or "–")
    if event.kind == "speed":
        return t("event.speed", down=fmt.bits(d.get("down")), up=fmt.bits(d.get("up")), ping=fmt.ms(d.get("ping")))
    return event.subject


def status(kind: Optional[str], score: Optional[int]) -> tuple[str, str]:
    """(headline, colour) for the overview and the sidebar."""
    if kind:
        return t(f"status.{kind}"), theme.PROBLEM.get(kind, theme.RED)
    if score is None:
        return t("status.waiting"), theme.DIM
    if score >= 80:
        return t("status.good"), theme.GOOD
    if score >= 55:
        return t("status.fair"), theme.WARN
    return t("status.poor"), theme.RED
