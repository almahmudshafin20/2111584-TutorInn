"""Admin API.

The Admin routes are split by responsibility into the modules of this package. This module
combines their routers in a fixed order so ``main.py`` keeps including a single
``admin.router``.
"""

from fastapi import APIRouter

from ...core.rbac import ADMIN_PERMISSION_MATRIX, require_admin_permission
from ...services.csv_export import csv_cell as _csv_cell
from . import account_status, accounts, activity, deletions, exports, former_users, interests, learning, overview, requests, tutors

router = APIRouter()
for _module in (overview, accounts, account_status, tutors, requests, activity, learning, exports, interests, deletions, former_users):
    router.include_router(_module.router)

__all__ = ["ADMIN_PERMISSION_MATRIX", "require_admin_permission", "router", "_csv_cell"]
