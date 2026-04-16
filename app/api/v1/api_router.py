from fastapi import APIRouter

from app.domains.auth.router import router as auth_router
from app.domains.user.router import router as user_router
from app.domains.nest.router import router as nest_router
from app.domains.checklist.routers.checklist_router import router as checklist_router
from app.domains.checklist.routers.analysis_router import router as analysis_router
from app.domains.checklist.routers.report_router import router as report_router
from app.domains.checklist.routers.risk_router import router as risk_router
from app.domains.checklist.routers.insurance_router import router as insurance_router
from app.domains.notification.router import router as notification_router
from app.domains.clause.router import router as clause_router

api_router = APIRouter()

# Auth & User
api_router.include_router(auth_router, prefix="/auth", tags=["Authentication"])
api_router.include_router(user_router, prefix="/users", tags=["Users"])

# Nest
api_router.include_router(nest_router, prefix="/nests", tags=["Nests"])

# Checklist
api_router.include_router(
    checklist_router, prefix="/nests/{nestId}/checklist", tags=["Checklist"]
)
api_router.include_router(
    analysis_router, prefix="/nests/{nestId}/analysis", tags=["Analysis"]
)
api_router.include_router(
    risk_router, prefix="/nests/{nestId}/analysis", tags=["Risk Analysis"]
)
api_router.include_router(
    insurance_router, prefix="/nests/{nestId}/analysis", tags=["Insurance Analysis"]
)
api_router.include_router(
    report_router, prefix="/nests/{nestId}/reports", tags=["Report"]
)

# Clause
api_router.include_router(
    clause_router, prefix="/nests/{nestId}/analysis/clauses", tags=["Clause"]
)

# Notifications
api_router.include_router(
    notification_router, prefix="/notifications", tags=["Notifications"]
)
