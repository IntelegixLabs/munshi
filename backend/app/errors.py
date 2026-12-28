"""Errors shared by repositories, services and routes."""

from __future__ import annotations


class RecordNotFound(Exception):
    """A record does not exist for the signed-in shop.

    A record that belongs to another shop raises the same error, so the response never
    shows that the record exists (requirement 4.7).
    """
