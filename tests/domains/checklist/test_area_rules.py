"""임대차신고제 대상 지역 판별 함수 단위 테스트."""

from app.domains.checklist.factory.area_rules import is_lease_report_target_area


class TestMetroAndSpecialCities:
    def test_seoul(self):
        assert is_lease_report_target_area("서울특별시 마포구 월드컵북로 1") is True

    def test_gyeonggi(self):
        assert is_lease_report_target_area("경기도 수원시 장안구 정조로 1") is True

    def test_incheon(self):
        assert is_lease_report_target_area("인천광역시 남동구 소래역로 1") is True

    def test_busan(self):
        assert is_lease_report_target_area("부산광역시 해운대구 해운대로 1") is True

    def test_daegu(self):
        assert is_lease_report_target_area("대구광역시 중구 달구벌대로 1") is True

    def test_daejeon(self):
        assert is_lease_report_target_area("대전광역시 서구 둔산로 1") is True

    def test_gwangju(self):
        assert is_lease_report_target_area("광주광역시 북구 첨단과기로 1") is True

    def test_ulsan(self):
        assert is_lease_report_target_area("울산광역시 남구 삼산로 1") is True

    def test_sejong(self):
        assert is_lease_report_target_area("세종특별자치시 한누리대로 1") is True

    def test_jeju(self):
        assert is_lease_report_target_area("제주특별자치도 제주시 중앙로 1") is True


class TestMetroGunIsTarget:
    """수도권(경기·인천) 군 지역은 수도권 전역 규칙으로 신고 대상이다."""

    def test_gyeonggi_yangpyeong_gun_is_target(self):
        """경기도 군 지역은 수도권 전역 조건에 의해 신고 대상."""
        assert is_lease_report_target_area("경기도 양평군 양평읍 중앙로 1") is True

    def test_gyeonggi_gapyeong_gun_is_target(self):
        assert is_lease_report_target_area("경기도 가평군 가평읍 가평로 1") is True

    def test_gyeonggi_yeoncheon_gun_is_target(self):
        assert is_lease_report_target_area("경기도 연천군 연천읍 연천로 1") is True

    def test_incheon_ganghwa_gun_is_target(self):
        """인천 강화군도 수도권 전역 조건에 의해 신고 대상."""
        assert is_lease_report_target_area("인천광역시 강화군 강화읍 갑곳리 1") is True

    def test_incheon_ongjin_gun_is_target(self):
        assert is_lease_report_target_area("인천광역시 옹진군 북도면 장봉로 1") is True


class TestDoSiTarget:
    """지방 도(道) 지역 중 시(市)는 신고 대상."""

    def test_chungnam_cheonan(self):
        assert is_lease_report_target_area("충청남도 천안시 서북구 번영로 1") is True

    def test_jeonnam_yeosu(self):
        assert is_lease_report_target_area("전라남도 여수시 웅천동로 1") is True

    def test_gyeongnam_changwon(self):
        assert is_lease_report_target_area("경상남도 창원시 의창구 중앙대로 1") is True

    def test_gangwon_chuncheon(self):
        assert is_lease_report_target_area("강원특별자치도 춘천시 중앙로 1") is True


class TestDoGunExcluded:
    """지방 도(道) 지역 중 군(郡)은 신고 제외."""

    def test_jeonnam_goheung(self):
        assert is_lease_report_target_area("전라남도 고흥군 고흥읍 중앙로 1") is False

    def test_gyeongbuk_uiseong(self):
        assert is_lease_report_target_area("경상북도 의성군 의성읍 충효로 1") is False

    def test_chungbuk_okcheon(self):
        assert is_lease_report_target_area("충청북도 옥천군 옥천읍 중앙로 1") is False

    def test_gangwon_inje(self):
        assert (
            is_lease_report_target_area("강원특별자치도 인제군 인제읍 인제로 1")
            is False
        )


class TestEdgeCases:
    def test_empty_string(self):
        assert is_lease_report_target_area("") is False

    def test_unknown_address(self):
        assert is_lease_report_target_area("알 수 없는 주소 123") is False
