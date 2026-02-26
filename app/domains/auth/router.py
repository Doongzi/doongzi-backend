from fastapi import APIRouter

router = APIRouter()


# 임시 엔드포인트 (테스트용)
@router.get("/test")
async def auth_test():
    return {"msg": "auth router is working"}
