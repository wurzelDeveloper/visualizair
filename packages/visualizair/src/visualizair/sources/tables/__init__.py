"""Reader for tables with one row per position: CSV, Parquet and Feather (Arrow) files.

``inspect`` recognises the format of each file (``files``), finds out which column plays which role (``parts``, with the
profiles) and measures the units (``survey``). Files that turn out alike are collected in a ``Part``; ``read`` turns every
part into one query (``sql``) and joins them by column name. So an import may mix files with different columns, units
and formats, as long as each file is clear in itself.
"""

from .reader import TableReader

__all__ = ["TableReader"]
