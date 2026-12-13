"""Tender source adapters. Importing this package registers them (see base.load_adapters)."""

from app.adapters.tenders import generic_table, kppra, ppra_epms

__all__ = ["generic_table", "kppra", "ppra_epms"]
