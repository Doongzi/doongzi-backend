"""OCR 파서 단위 테스트."""

import pytest

from app.domains.checklist.services.ocr_parser import (
    find_eulgu_section,
    find_gapgu_section,
    extract_mortgage_amounts,
    extract_tenant_deposit_amounts,
    detect_rights_infringement,
    detect_rights_infringement_in_section,
    parse_ocr_for_insurance,
    parse_korean_amount,
    normalize_amount_string,
)


class TestFindEulguSection:
    """을구 섹션 찾기 테스트."""

    def test_finds_eulgu_section(self) -> None:
        ocr_data = {
            "sections": [
                {"section": {"name": "표제부"}},
                {"section": {"name": "갑구(소유권에 관한 사항)"}},
                {"section": {"name": "을구(소유권 이외의 권리에 관한 사항)"}},
            ]
        }
        result = find_eulgu_section(ocr_data)
        assert result is not None
        assert "을구" in result["section"]["name"]

    def test_returns_none_when_no_eulgu(self) -> None:
        ocr_data = {
            "sections": [
                {"section": {"name": "표제부"}},
                {"section": {"name": "갑구(소유권에 관한 사항)"}},
            ]
        }
        result = find_eulgu_section(ocr_data)
        assert result is None

    def test_handles_empty_sections(self) -> None:
        assert find_eulgu_section({"sections": []}) is None
        assert find_eulgu_section({}) is None


class TestFindGapguSection:
    """갑구 섹션 찾기 테스트."""

    def test_finds_gapgu_section(self) -> None:
        ocr_data = {
            "sections": [
                {"section": {"name": "표제부"}},
                {"section": {"name": "갑구(소유권에 관한 사항)"}},
                {"section": {"name": "을구(소유권 이외의 권리에 관한 사항)"}},
            ]
        }
        result = find_gapgu_section(ocr_data)
        assert result is not None
        assert "갑구" in result["section"]["name"]

    def test_returns_none_when_no_gapgu(self) -> None:
        ocr_data = {
            "sections": [
                {"section": {"name": "표제부"}},
                {"section": {"name": "을구(소유권 이외의 권리에 관한 사항)"}},
            ]
        }
        result = find_gapgu_section(ocr_data)
        assert result is None


class TestExtractMortgageAmounts:
    """근저당 채권최고액 추출 테스트."""

    def test_extracts_active_mortgage(self) -> None:
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "근저당권설정"},
                        "권리자 및 기타사항": {
                            "text_active": "채권최고액 금120,000,000원"
                        },
                    },
                }
            ]
        }
        amounts = extract_mortgage_amounts(eulgu)
        assert amounts == [120_000_000]

    def test_ignores_canceled_mortgage(self) -> None:
        eulgu = {
            "rows": [
                {
                    "row_status": "canceled",
                    "data": {
                        "등기목적": {"text_active": "근저당권설정"},
                        "권리자 및 기타사항": {
                            "text_active": "채권최고액 금100,000,000원"
                        },
                    },
                }
            ]
        }
        amounts = extract_mortgage_amounts(eulgu)
        assert amounts == []

    def test_extracts_multiple_mortgages(self) -> None:
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "근저당권설정"},
                        "권리자 및 기타사항": {
                            "text_active": "채권최고액 금100,000,000원"
                        },
                    },
                },
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "근저당권설정"},
                        "권리자 및 기타사항": {
                            "text_active": "채권최고액 금50,000,000원"
                        },
                    },
                },
            ]
        }
        amounts = extract_mortgage_amounts(eulgu)
        assert amounts == [100_000_000, 50_000_000]


class TestExtractTenantDepositAmounts:
    """주택임차권 보증금 추출 테스트."""

    def test_extracts_tenant_deposit(self) -> None:
        """주택임차권 보증금을 추출합니다."""
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "주택임차권"},
                        "권리자 및 기타사항": {
                            "text_active": "임차보증금 금283,000,000원\n범위 3층 304호"
                        },
                    },
                }
            ]
        }
        amounts = extract_tenant_deposit_amounts(eulgu)
        assert amounts == [283_000_000]

    def test_ignores_canceled_tenant_deposit(self) -> None:
        """말소된 주택임차권은 무시합니다."""
        eulgu = {
            "rows": [
                {
                    "row_status": "canceled",
                    "data": {
                        "등기목적": {"text_active": "주택임차권"},
                        "권리자 및 기타사항": {
                            "text_active": "임차보증금 금200,000,000원"
                        },
                    },
                }
            ]
        }
        amounts = extract_tenant_deposit_amounts(eulgu)
        assert amounts == []

    def test_extracts_multiple_tenant_deposits(self) -> None:
        """여러 주택임차권 보증금을 추출합니다."""
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "주택임차권"},
                        "권리자 및 기타사항": {
                            "text_active": "임차보증금 금100,000,000원"
                        },
                    },
                },
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "임차권"},
                        "권리자 및 기타사항": {
                            "text_active": "임차보증금 금50,000,000원"
                        },
                    },
                },
            ]
        }
        amounts = extract_tenant_deposit_amounts(eulgu)
        assert amounts == [100_000_000, 50_000_000]


class TestDetectRightsInfringement:
    """권리침해 탐지 테스트."""

    def test_detects_seizure(self) -> None:
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {"등기목적": {"text_active": "압류"}},
                }
            ]
        }
        result = detect_rights_infringement(eulgu)
        assert "압류" in result

    def test_detects_provisional_seizure(self) -> None:
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {"등기목적": {"text_active": "가압류"}},
                }
            ]
        }
        result = detect_rights_infringement(eulgu)
        assert "가압류" in result

    def test_ignores_canceled_infringement(self) -> None:
        eulgu = {
            "rows": [
                {
                    "row_status": "canceled",
                    "data": {"등기목적": {"text_active": "경매"}},
                }
            ]
        }
        result = detect_rights_infringement(eulgu)
        assert result == []

    def test_no_duplicates(self) -> None:
        eulgu = {
            "rows": [
                {"row_status": "active", "data": {"등기목적": {"text_active": "압류"}}},
                {"row_status": "active", "data": {"등기목적": {"text_active": "압류"}}},
            ]
        }
        result = detect_rights_infringement(eulgu)
        assert result == ["압류"]


class TestParseOcrForInsurance:
    """통합 파싱 테스트."""

    def test_returns_defaults_for_none(self) -> None:
        result = parse_ocr_for_insurance(None)
        assert result["has_ocr_data"] is False
        assert result["mortgage_total"] == 0
        assert result["tenant_deposit_total"] == 0

    def test_parses_complete_data(self) -> None:
        ocr_data = {
            "sections": [
                {
                    "section": {"name": "을구(소유권 이외의 권리에 관한 사항)"},
                    "rows": [
                        {
                            "row_status": "active",
                            "data": {
                                "등기목적": {"text_active": "근저당권설정"},
                                "권리자 및 기타사항": {
                                    "text_active": "채권최고액 금100,000,000원"
                                },
                            },
                        },
                        {
                            "row_status": "active",
                            "data": {"등기목적": {"text_active": "가압류"}},
                        },
                    ],
                }
            ]
        }
        result = parse_ocr_for_insurance(ocr_data)
        assert result["has_ocr_data"] is True
        assert result["mortgage_total"] == 100_000_000
        assert result["has_rights_infringement"] is True
        assert "가압류" in result["rights_infringement_details"]

    def test_detects_rights_infringement_from_gapgu(self) -> None:
        """갑구에서 권리침해를 탐지합니다."""
        ocr_data = {
            "sections": [
                {
                    "section": {"name": "갑구(소유권에 관한 사항)"},
                    "rows": [
                        {
                            "row_status": "active",
                            "data": {"등기목적": {"text_active": "강제경매개시결정"}},
                        },
                        {
                            "row_status": "active",
                            "data": {"등기목적": {"text_active": "압류"}},
                        },
                    ],
                },
                {
                    "section": {"name": "을구(소유권 이외의 권리에 관한 사항)"},
                    "rows": [],
                },
            ]
        }
        result = parse_ocr_for_insurance(ocr_data)
        assert result["has_rights_infringement"] is True
        assert "강제경매" in result["rights_infringement_details"]
        assert "압류" in result["rights_infringement_details"]

    def test_extracts_tenant_deposit_as_prior_lien(self) -> None:
        """주택임차권 보증금을 선순위채권으로 추출합니다."""
        ocr_data = {
            "sections": [
                {
                    "section": {"name": "을구(소유권 이외의 권리에 관한 사항)"},
                    "rows": [
                        {
                            "row_status": "active",
                            "data": {
                                "등기목적": {"text_active": "주택임차권"},
                                "권리자 및 기타사항": {
                                    "text_active": "임차보증금 금283,000,000원"
                                },
                            },
                        },
                    ],
                }
            ]
        }
        result = parse_ocr_for_insurance(ocr_data)
        assert result["tenant_deposit_total"] == 283_000_000

    def test_parses_gapgu_and_eulgu_together(self) -> None:
        """갑구와 을구를 함께 분석합니다."""
        ocr_data = {
            "sections": [
                {
                    "section": {"name": "갑구(소유권에 관한 사항)"},
                    "rows": [
                        {
                            "row_status": "active",
                            "data": {"등기목적": {"text_active": "가압류"}},
                        },
                    ],
                },
                {
                    "section": {"name": "을구(소유권 이외의 권리에 관한 사항)"},
                    "rows": [
                        {
                            "row_status": "active",
                            "data": {
                                "등기목적": {"text_active": "근저당권설정"},
                                "권리자 및 기타사항": {
                                    "text_active": "채권최고액 금50,000,000원"
                                },
                            },
                        },
                        {
                            "row_status": "active",
                            "data": {
                                "등기목적": {"text_active": "주택임차권"},
                                "권리자 및 기타사항": {
                                    "text_active": "임차보증금 금100,000,000원"
                                },
                            },
                        },
                    ],
                },
            ]
        }
        result = parse_ocr_for_insurance(ocr_data)
        assert result["has_ocr_data"] is True
        assert result["mortgage_total"] == 50_000_000
        assert result["tenant_deposit_total"] == 100_000_000
        assert result["has_rights_infringement"] is True
        assert "가압류" in result["rights_infringement_details"]


class TestParseKoreanAmount:
    """한글 금액 파싱 테스트."""

    @pytest.mark.parametrize(
        "text,expected",
        [
            ("1억", 100_000_000),
            ("1억2천만", 120_000_000),
            ("1억2000만", 120_000_000),
            ("일억이천만", 120_000_000),
            ("5천만", 50_000_000),
            ("3억5천만", 350_000_000),
            ("120000000", 120_000_000),
            ("1,200,000", 1_200_000),
        ],
    )
    def test_parses_various_formats(self, text: str, expected: int) -> None:
        result = parse_korean_amount(text)
        assert result == expected

    def test_returns_none_for_empty(self) -> None:
        assert parse_korean_amount("") is None
        assert parse_korean_amount(None) is None  # type: ignore


class TestNormalizeAmountString:
    """금액 문자열 정규화 테스트."""

    @pytest.mark.parametrize(
        "text,expected",
        [
            ("120,000,000", 120_000_000),
            ("120000000", 120_000_000),
            ("120 000 000", 120_000_000),
            ("1억2천만", 120_000_000),
            ("금1억2천만원", 120_000_000),  # 금, 원은 파서가 무시
        ],
    )
    def test_normalizes_various_formats(self, text: str, expected: int | None) -> None:
        result = normalize_amount_string(text)
        assert result == expected


class TestExtractMortgageAmountsKorean:
    """한글 금액 추출 테스트."""

    def test_extracts_korean_amount(self) -> None:
        """한글 금액 표기를 파싱합니다."""
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "근저당권설정"},
                        "권리자 및 기타사항": {
                            "text_active": "채권최고액 금1억2천만원"
                        },
                    },
                }
            ]
        }
        amounts = extract_mortgage_amounts(eulgu)
        assert amounts == [120_000_000]

    def test_extracts_mixed_format(self) -> None:
        """숫자+한글 혼합 표기를 파싱합니다."""
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "근저당권설정"},
                        "권리자 및 기타사항": {
                            "text_active": "채권최고액 금3억5000만원"
                        },
                    },
                }
            ]
        }
        amounts = extract_mortgage_amounts(eulgu)
        assert amounts == [350_000_000]

    def test_extracts_with_spaces(self) -> None:
        """공백이 포함된 금액을 파싱합니다."""
        eulgu = {
            "rows": [
                {
                    "row_status": "active",
                    "data": {
                        "등기목적": {"text_active": "근저당권설정"},
                        "권리자 및 기타사항": {
                            "text_active": "채권최고액 금 120,000,000 원"
                        },
                    },
                }
            ]
        }
        amounts = extract_mortgage_amounts(eulgu)
        assert amounts == [120_000_000]
