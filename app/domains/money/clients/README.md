# client 구조
```
domains/money/
├── router.py
├── service.py
├── schemas.py
├── enums.py
└── clients/
    ├── __init__.py
    ├── kb_client.py              # 1. KB시세
    ├── rtech_client.py           # 2. 부동산테크 시세
    ├── realtyprice_client.py     # 3,4,5. 공시가격 알리미 (공동주택/개별단독/개별공시지가)
    ├── hometax_client.py         # 6. 국세청 홈택스 (오피스텔·상업용 기준시가)
    ├── safe_jeonse_client.py     # 7. 안심전세 앱 참고시세
    ├── building_standard_client.py  # 8. 건물 시가표준액 (지자체/위택스)
    ├── real_transaction_client.py   # 9. 실거래가 (등기부등본 매매가)
    └── presale_client.py         # 10. 분양가격 조회
```