"""HTTP routes. Each module is thin: it parses the request, calls a repository or
service, and returns a schema. The API is mounted under ``/api/v1``."""

from fastapi import APIRouter

from app.routes import credit_sales, supplier_link
from app.routes import ask
from app.routes import actions, auth, bills, disputes, exports, gstr2b, health, items, parties, payments, reports, stock

API_PREFIX = "/api/v1"

api_router = APIRouter(prefix=API_PREFIX)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(parties.router)
api_router.include_router(bills.router)
api_router.include_router(disputes.bill_delivery_router)
api_router.include_router(disputes.router)
api_router.include_router(supplier_link.router)
api_router.include_router(supplier_link.public_router)
api_router.include_router(payments.router)
api_router.include_router(payments.calendar_router)
api_router.include_router(actions.router)
api_router.include_router(ask.router)
api_router.include_router(credit_sales.router)
api_router.include_router(gstr2b.router)
api_router.include_router(reports.router)
api_router.include_router(exports.router)
api_router.include_router(items.router)
api_router.include_router(items.price_watch_router)
api_router.include_router(stock.router)
api_router.include_router(stock.reorder_router)
api_router.include_router(stock.alias_router)
