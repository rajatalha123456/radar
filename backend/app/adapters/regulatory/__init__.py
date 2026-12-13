"""Regulatory source adapters. Importing this package registers them (see base.load_adapters)."""

from app.adapters.regulatory import generic_list

__all__ = ["generic_list"]
