"""OCR 파서 단위 테스트."""

from app.domains.checklist.services.ocr_parser import (
    find_eulgu_section,
    extract_mortgage_amounts,
    detect_rights_infringement,
    parse_ocr_for_insurance,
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
