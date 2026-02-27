import enum


class ProviderEnum(str, enum.Enum):
    LOCAL = "LOCAL"
    GOOGLE = "GOOGLE"
    KAKAO = "KAKAO"
    NAVER = "NAVER"


class KoreanEnum(str, enum.Enum):
    def __new__(cls, value, name_ko):
        obj = str.__new__(cls, value)
        obj._value_ = value
        obj.name_ko = name_ko
        return obj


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


class PropertyTypeEnum(KoreanEnum):
    APARTMENT = ("APARTMENT", "아파트")
    OFFICETEL = ("OFFICETEL", "오피스텔")
    VILLA = ("VILLA", "연립다세대")
    DETACHED = ("DETACHED", "단독")
    MULTI_FAMILY = ("MULTI_FAMILY", "다가구")


class DocumentTypeEnum(KoreanEnum):
    REGISTRY = ("REGISTRY", "등기부등본")
    LEDGER = ("LEDGER", "건축물대장")
    CONTRACT = ("CONTRACT", "임대차계약서")


class RiskLevelEnum(KoreanEnum):
    SAFE = ("SAFE", "안전")
    CAUTION = ("CAUTION", "주의")
    DANGER = ("DANGER", "위험")
    CRITICAL = ("CRITICAL", "심각")
