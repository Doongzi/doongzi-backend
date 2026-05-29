import enum


class KoreanEnum(str, enum.Enum):
    def __new__(cls, value, name_ko):
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.name_ko = name_ko
        return obj


class ProviderEnum(KoreanEnum):
    LOCAL = ("LOCAL", "일반 계정")
    GOOGLE = ("GOOGLE", "구글 계정")
    KAKAO = ("KAKAO", "카카오 계정")
    NAVER = ("NAVER", "네이버 계정")


class IssueTypeEnum(KoreanEnum):
    BUG = ("BUG", "오류 보고")
    QNA = ("QNA", "질문")
    FEATURE = ("FEATURE", "기능 요청")
    OTHER = ("OTHER", "기타")


class StageEnum(KoreanEnum):
    PRE = ("PRE", "계약 전")
    CONTRACT = ("CONTRACT", "계약 중")
    POST = ("POST", "계약 후")


class PriorityEnum(KoreanEnum):
    REQUIRED = ("REQUIRED", "필수")
    RECOMMENDED = ("RECOMMENDED", "권장")
    OPTIONAL = ("OPTIONAL", "선택")


class ContractTypeEnum(KoreanEnum):
    JEONSE = ("JEONSE", "전세")
    WOLSE = ("WOLSE", "월세")


class PropertyTypeEnum(KoreanEnum):
    APARTMENT = ("APARTMENT", "아파트")
    OFFICETEL = ("OFFICETEL", "오피스텔")
    VILLA = ("VILLA", "연립다세대")
    DETACHED = ("DETACHED", "단독")
    DAGAGU = ("DAGAGU", "다가구")


class DocumentTypeEnum(KoreanEnum):
    REGISTRY = ("REGISTRY", "등기부등본")
    LEDGER = ("LEDGER", "건축물대장")
    CONTRACT = ("CONTRACT", "임대차계약서")


class LedgerTypeEnum(KoreanEnum):
    EXCLUSIVE = ("EXCLUSIVE", "전유부")
    TITLE = ("TITLE", "표제부")
    GENERAL = ("GENERAL", "일반건축물")
    MULTI_FAMILY = ("MULTI_FAMILY", "다가구")
    SUMMARY_TITLE = ("SUMMARY_TITLE", "총괄표제부")
    DORMITORY = ("DORMITORY", "임대형기숙사")


class FileRoleEnum(KoreanEnum):
    PRIMARY = ("PRIMARY", "사용자 제공")
    ANALYSIS = ("ANALYSIS", "내부 분석")


class RiskLevelEnum(KoreanEnum):
    SAFE = ("SAFE", "안전")
    CAUTION = ("CAUTION", "주의")
    DANGER = ("DANGER", "위험")
    CRITICAL = ("CRITICAL", "심각")


class InsuranceStatusEnum(KoreanEnum):
    """보증보험 가입 가능 여부 판정 상태."""

    ELIGIBLE = ("ELIGIBLE", "가입 가능")
    INELIGIBLE = ("INELIGIBLE", "가입 불가")
    PENDING = ("PENDING", "판정 보류")


class UserRoleEnum(KoreanEnum):
    USER = ("USER", "일반 사용자")
    ADMIN = ("ADMIN", "관리자")


class EmailPurposeEnum(KoreanEnum):
    SIGNUP = ("SIGNUP", "회원가입")
    PASSWORD_RESET = ("PASSWORD_RESET", "비밀번호 재설정")


class ChecklistStatusEnum(KoreanEnum):
    LOCKED = ("LOCKED", "잠김")
    TODO = ("TODO", "미완료")
    SUCCESS = ("SUCCESS", "완료")


class TaskStatusEnum(KoreanEnum):
    PENDING = ("PENDING", "대기 중")
    PROCESSING = ("PROCESSING", "처리 중")
    SUCCESS = ("SUCCESS", "완료")
    FAILED = ("FAILED", "실패")


class IssuanceTriggeredByEnum(KoreanEnum):
    AUTO = ("AUTO", "자동 발급")
    MANUAL = ("MANUAL", "수동 발급")
    MANUAL_UPLOAD = ("MANUAL_UPLOAD", "사용자 직접 업로드")


class RegistryChangeStatusEnum(KoreanEnum):
    PENDING = ("PENDING", "변동 확인 대기")
    UNCHANGED = ("UNCHANGED", "변동 없음")
    CHANGED = ("CHANGED", "변동 있음")
    FAILED = ("FAILED", "변동 확인 실패")


class IssuanceErrorCodeEnum(KoreanEnum):
    DUPLICATE_PAYMENT = ("DUPLICATE_PAYMENT", "중복결제")
    INSUFFICIENT_BALANCE = ("INSUFFICIENT_BALANCE", "잔액 부족")
    STALE_PENDING = ("STALE_PENDING", "대기 태스크 시간 초과")
    AUTOMATION_FAILED = ("AUTOMATION_FAILED", "자동 발급 실패")
    UPLOAD_FAILED = ("UPLOAD_FAILED", "파일 업로드 실패")
    SAVE_FAILED = ("SAVE_FAILED", "발급 결과 저장 실패")
    DISPATCH_FAILED = ("DISPATCH_FAILED", "발급 태스크 전송 실패")
    STALE_PROCESSING = ("STALE_PROCESSING", "처리 중 태스크 시간 초과")
    WORKER_DEAD = ("WORKER_DEAD", "워커 사망")
    UNKNOWN = ("UNKNOWN", "알 수 없는 오류")


class NotificationReferenceTypeEnum(KoreanEnum):
    ISSUANCE = ("ISSUANCE", "문서 발급")


class OcrErrorCodeEnum(KoreanEnum):
    DISPATCH_FAILED = ("DISPATCH_FAILED", "OCR 태스크 전송 실패")
    OCR_FAILED = ("OCR_FAILED", "OCR 처리 실패")
    SAVE_FAILED = ("SAVE_FAILED", "OCR 결과 저장 실패")
    STALE_PENDING = ("STALE_PENDING", "대기 태스크 시간 초과")
    STALE_PROCESSING = ("STALE_PROCESSING", "처리 중 태스크 시간 초과")
    WORKER_DEAD = ("WORKER_DEAD", "워커 사망")
    UNKNOWN = ("UNKNOWN", "알 수 없는 오류")


class ClauseStatusEnum(KoreanEnum):
    TOXIC_MANDATORY = ("TOXIC_MANDATORY", "독소(강행규정위반)")
    TOXIC_CONDITIONAL = ("TOXIC_CONDITIONAL", "독소(상황따라유효)")
    CAUTION = ("CAUTION", "주의")
    NORMAL = ("NORMAL", "정상")


class ClauseErrorCodeEnum(KoreanEnum):
    DISPATCH_FAILED = ("DISPATCH_FAILED", "분석 태스크 전송 실패")
    ANALYSIS_FAILED = ("ANALYSIS_FAILED", "RAG 분석 처리 실패")
    LLM_FAILED = ("LLM_FAILED", "LLM 호출 실패")
    STALE_PENDING = ("STALE_PENDING", "대기 태스크 시간 초과")
    STALE_PROCESSING = ("STALE_PROCESSING", "처리 중 태스크 시간 초과")
    WORKER_DEAD = ("WORKER_DEAD", "워커 사망")
    UNKNOWN = ("UNKNOWN", "알 수 없는 오류")
