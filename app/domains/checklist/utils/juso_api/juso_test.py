"""행안부 주소 Search API 응답 확인용 테스트 스크립트."""

import asyncio
import json
import os

import httpx
from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(".env.local"))

API_KEY = os.getenv("JUSO_API_KEY")

SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"

TEST_ADDRESS = "서울특별시 강남구 삼성동 159"


async def main() -> None:
    """Search API 호출 후 원본 응답을 출력한다."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            SEARCH_URL,
            params={
                "confmKey": API_KEY,
                "keyword": TEST_ADDRESS,
                "resultType": "json",
                "countPerPage": "1",
                "currentPage": "1",
            },
            timeout=10.0,
        )
        data = resp.json()
        print("=" * 60)
        print("[Search 응답]")
        print("=" * 60)
        print(json.dumps(data, indent=2, ensure_ascii=False))


asyncio.run(main())
