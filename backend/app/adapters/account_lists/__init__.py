"""Account-list source adapters (public lists of organisations). Importing registers them."""

from app.adapters.account_lists import generic_list

__all__ = ["generic_list"]
