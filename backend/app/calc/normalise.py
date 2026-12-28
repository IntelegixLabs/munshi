"""Bill number normalisation for GSTR-2B matching (requirement 15.7).

The rule lives in ``rules.checks`` so the duplicate check, the stored ``bill_number_norm``
column and the matcher always agree. This module re-exports it for the calc package.
"""

from app.rules.checks import normalise_bill_number

__all__ = ["normalise_bill_number"]
