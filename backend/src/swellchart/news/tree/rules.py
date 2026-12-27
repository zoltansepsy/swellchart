"""Which items of Tree News are shown (#140). Code, not settings. An item passes every step or is
held back with the first reason: kind, form, who, what, outlet. The store adds the last one, a text
that was already shown within a day."""

from __future__ import annotations

from swellchart.domain import NewsHeldBack, NewsKind, NewsSource
from swellchart.news.model import Labels
from swellchart.news.topics import label
from swellchart.news.tree.accounts import CRYPTO_ROLES, account_of
from swellchart.news.tree.parse import DIRECT_HOSTS, LEFT_OUT_HOSTS, Parsed, on_host


def judge(item: Parsed) -> tuple[NewsHeldBack | None, Labels]:
    """The labels of a held back item have no subject, so that no reader shows it."""
    account = account_of(item.author) if item.kind is NewsKind.POST else None
    labels = label(
        NewsSource.TREE,
        item.title,
        crypto_site=account is not None and account.role in CRYPTO_ROLES,
    )
    held = _held_back(item, listed=account is not None, relevant=bool(labels.about))
    return held, labels if held is None else Labels((), labels.topic)


def _held_back(item: Parsed, *, listed: bool, relevant: bool) -> NewsHeldBack | None:
    if item.kind is NewsKind.UNKNOWN:
        return NewsHeldBack.KIND
    if item.thread:  # before reply: a later part of a thread is a reply to oneself
        return NewsHeldBack.THREAD
    if item.reply:
        return NewsHeldBack.REPLY
    if item.repost:
        return NewsHeldBack.REPOST
    if item.kind is NewsKind.POST and not listed:
        return NewsHeldBack.ACCOUNT
    if not relevant:
        return NewsHeldBack.WORDS
    if item.kind is not NewsKind.POST and on_host(
        item.host or "", (*DIRECT_HOSTS, *LEFT_OUT_HOSTS)
    ):
        return NewsHeldBack.OUTLET
    return None
