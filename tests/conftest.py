"""공통 pytest fixture."""

from __future__ import annotations

import os


def pytest_configure(config):
    """커스텀 마커 등록 및 테스트용 환경변수 설정.

    pytest 진행 시,
    앱의 settings 모듈이 로드되기 전에 환경 변수가 미리 주입되어 있어야 하기 때문에,
    원할한 테스트 실행을 위해 pytest configure 시점에 필요한 env를 미리 설정해주어야 한다.

    참고로, 이곳에서 주입된 환경변수는 pytest 프로세스 실행 중에만 유효하며, 
    pytest가 종료되면 원래 환경변수로 돌아간다.
    (테스트 런타임 중에만 주입.)

    따라서 test 종료 후 자연스럽게 소멸하며, github actions 등 CI 환경에도 영향을 주지 않는다.
    """
    # 테스트용 환경변수 설정 (더미 값)
    # 실제 외부 서비스 연동이 필요한 테스트는 @pytest.mark.integration으로 분리
    test_env_vars = {
        "ENV_MODE": "test",
        "JWT_SECRET_KEY": "test-jwt-secret-key-for-unit-tests",
        "POSTGRES_USER": "test_user",
        "POSTGRES_PASSWORD": "test_password",
        "POSTGRES_DB": "test_db",
        "POSTGRES_HOST": "localhost",
        "S3_BUCKET_NAME": "test-bucket",
        "JUSO_API_KEY": "test-juso-api-key",
        "IROS_PHONE_NUMBER": "01012345678",
        "IROS_TEMPORARY_PASSWORD": "test-iros-password",
        "PAYMENT_CODE_1": "test-payment-code-1",
        "PAYMENT_CODE_2": "test-payment-code-2",
        "PREPAYMENT_PASSWORD": "test-prepayment-password",
        "BUILDING_REGISTER_SERVICE_KEY": "test-building-register-key",
    }

    # 환경변수가 없을 때만 테스트용 더미 값을 환경변수로 주입
    for key, value in test_env_vars.items():
        if key not in os.environ:
            os.environ[key] = value

    # 커스텀 마커 등록
    config.addinivalue_line(
        "markers", "integration: 실제 외부 API 호출 (네트워크 필요)"
    )
