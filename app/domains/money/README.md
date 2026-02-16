## 개요
집 시세 조회 로직을 구현한 디렉토리입니다.
책임자 : 나정현

## 디렉토리 구조
```bash
domains/
└── money/
    ├── router.py        # API 엔드포인트 정의
    ├── service.py       # 주택가격 산정 비즈니스 로직 (핵심)
    ├── schemas.py       # 요청/응답 DTO
    ├── enums.py         # 주택 유형 등 Enum 정의
    └── clients/         # 외부 API 연동 (여러 곳 호출하므로 분리)
        ├── __init__.py
        ├── kb_client.py          # 1. KB시세 조회 (onland.kbstar.com)
        ├── rtech_client.py       # 2. 부동산테크 시세 (rtech.or.kr)
        ├── realtyprice_client.py # 3,4,5. 부동산공시가격 알리미 (공동주택 / 개별단독 / 개별공시지가) (realtyprice.kr)
        ├── hometax_client.py     # 6. 국세청 홈택스 (오피스텔·상업용 기준시가)(hometax.go.kr)
        ├── safe_jeonse_client.py # 7. 안심전세 앱 참고시세
        ├── building_standard_client.py # 8. 건물시가표준액
        ├── real_transaction_client.py # 9. 실거래가 (등기부등본 매매가)
        └── presale_client.py # 10. 분양가격 조회

```

## 주택유형 ENUM
```
APARTMENT = "apartment"           # 아파트
OFFICETEL = "officetel"           # 주거용 오피스텔
SENIOR_WELFARE = "senior_welfare" # 노인복지주택
ROWHOUSE = "rowhouse"             # 연립
MULTI_FAMILY = "multi_family"     # 다세대
DETACHED = "detached"             # 단독
MULTI_UNIT = "multi_unit"         # 다중, 다가구
```