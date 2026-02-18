import httpx
import asyncio
import json
import os
from dotenv import load_dotenv

load_dotenv() 

SERVICE_KEY = os.getenv("BUILDING_REGISTER_SERVICE_KEY")

async def get_raw_response():
    url = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
    
    params = {
        "serviceKey": SERVICE_KEY,
        "sigunguCd": "11680",  # 강남구
        "bjdongCd": "10500",   # 삼성동
        "platGbCd": "0",       # 대지구분
        "bun": "0159",         # 159번지
        "ji": "0000",          # 0호
        "_type": "json",       # JSON 요청
        "numOfRows": 10,
        "pageNo": 1
    }

    print(f"요청 시작...")

    async with httpx.AsyncClient() as client:
        response = await client.get(url, params=params, timeout=30.0)
        
        print(f"상태 코드: {response.status_code}")
        print(f"실제 호출된 URL: {response.url}")
        
        print("\n[서버 응답 원본 데이터]:")
        try:
            # JSON이면 예쁘게 출력
            data = response.json()
            print(json.dumps(data, indent=4, ensure_ascii=False))
        except:
            # JSON 아니면(XML 에러 등) 그냥 텍스트로 출력
            print(response.text)

if __name__ == "__main__":
    asyncio.run(get_raw_response())