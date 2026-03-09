import asyncio
<<<<<<< Updated upstream
from collections import Counter
from datetime import date
from typing import Any
=======
>>>>>>> Stashed changes

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_password_hash
from app.db.session import async_session_factory
from app.models.analysis import File, LLMReport
from app.models.checklist import ChecklistItem, ChecklistStatus
from app.models.enums import (
    DocumentTypeEnum,
    IssuanceErrorCodeEnum,
    IssueTypeEnum,
    PriorityEnum,
    PropertyTypeEnum,
    ProviderEnum,
    RiskLevelEnum,
    StageEnum,
    TaskStatusEnum,
    UserRoleEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest, PropertyType, TypeItemMapping
from app.models.price import TradePrice, UnderwaterRiskReport
from app.models.user import Issue, User

PROPERTY_TYPE_LABELS = {
    PropertyTypeEnum.APARTMENT: "Apartment",
    PropertyTypeEnum.OFFICETEL: "Officetel",
    PropertyTypeEnum.VILLA: "Villa",
    PropertyTypeEnum.DETACHED: "Detached",
    PropertyTypeEnum.MULTI_FAMILY: "Multi Family",
}

CHECKLIST_ITEM_SPECS = [
    {
        "key": "verify_identity",
        "stage": StageEnum.PRE,
        "title": "Verify landlord identity",
        "priority": PriorityEnum.REQUIRED,
        "content": {
            "summary": "Confirm the owner before paying any money.",
            "steps": [
                "Check the owner name on the registry.",
                "Match the owner with the contract party.",
            ],
            "documents": ["registry"],
        },
    },
    {
        "key": "match_address",
        "stage": StageEnum.PRE,
        "title": "Match the exact address",
        "priority": PriorityEnum.REQUIRED,
        "content": {
            "summary": "Make sure the road address and unit details are consistent.",
            "steps": [
                "Match road address and detail address.",
                "Check building name, dong, and ho if available.",
            ],
            "documents": ["registry", "ledger", "contract"],
        },
    },
    {
        "key": "review_contract_terms",
        "stage": StageEnum.CONTRACT,
        "title": "Review contract terms",
        "priority": PriorityEnum.REQUIRED,
        "content": {
            "summary": "Review deposit, rent, move-in date, and penalty clauses.",
            "steps": [
                "Check payment schedule.",
                "Check renewal and termination clauses.",
            ],
            "documents": ["contract"],
        },
    },
    {
        "key": "review_public_docs",
        "stage": StageEnum.CONTRACT,
        "title": "Review public records",
        "priority": PriorityEnum.RECOMMENDED,
        "content": {
            "summary": "Review registry and ledger before signing.",
            "steps": [
                "Check for liens or suspicious history.",
                "Check building usage and floor information.",
            ],
            "documents": ["registry", "ledger"],
        },
    },
    {
        "key": "collect_move_in_evidence",
        "stage": StageEnum.POST,
        "title": "Collect move-in evidence",
        "priority": PriorityEnum.RECOMMENDED,
        "content": {
            "summary": "Keep evidence after move-in.",
            "steps": [
                "Photograph condition issues.",
                "Store payment receipts and signed contract.",
            ],
            "documents": ["contract"],
        },
    },
    {
        "key": "archive_final_docs",
        "stage": StageEnum.POST,
        "title": "Archive final documents",
        "priority": PriorityEnum.OPTIONAL,
        "content": {
            "summary": "Archive all issued files and notes.",
            "steps": [
                "Store PDFs in one place.",
                "Keep a final summary report.",
            ],
            "documents": ["registry", "ledger", "contract"],
        },
    },
]

USER_SPECS = [
    {
        "key": "local_user",
        "email": "seed.local@example.com",
        "password": "Test1234!",
        "nickname": "seed_local",
        "provider": ProviderEnum.LOCAL,
        "role": UserRoleEnum.USER,
        "social_id": None,
        "profile_url": None,
    },
    {
        "key": "admin_user",
        "email": "seed.admin@example.com",
        "password": "Admin1234!",
        "nickname": "seed_admin",
        "provider": ProviderEnum.LOCAL,
        "role": UserRoleEnum.ADMIN,
        "social_id": None,
        "profile_url": None,
    },
    {
        "key": "google_user",
        "email": "seed.google@example.com",
        "password": None,
        "nickname": "seed_google",
        "provider": ProviderEnum.GOOGLE,
        "role": UserRoleEnum.USER,
        "social_id": "google-seed-001",
        "profile_url": "https://example.com/profiles/google-seed",
    },
    {
        "key": "kakao_user",
        "email": "seed.kakao@example.com",
        "password": None,
        "nickname": "seed_kakao",
        "provider": ProviderEnum.KAKAO,
        "role": UserRoleEnum.USER,
        "social_id": "kakao-seed-001",
        "profile_url": "https://example.com/profiles/kakao-seed",
    },
    {
        "key": "naver_user",
        "email": "seed.naver@example.com",
        "password": None,
        "nickname": "seed_naver",
        "provider": ProviderEnum.NAVER,
        "role": UserRoleEnum.USER,
        "social_id": "naver-seed-001",
        "profile_url": "https://example.com/profiles/naver-seed",
    },
]

NEST_SPECS = [
    {
        "key": "apartment_local",
        "user_key": "local_user",
        "type_code": PropertyTypeEnum.APARTMENT,
        "name": "Seed Apartment Nest",
        "address_road": "Seoul Demo-ro 101",
        "address_detail": "101-1203",
        "deposit": 320000000,
        "rent": 0,
        "memo": "[seed] apartment jeonse scenario",
        "image_url": None,
    },
    {
        "key": "officetel_google",
        "user_key": "google_user",
        "type_code": PropertyTypeEnum.OFFICETEL,
        "name": "Seed Officetel Nest",
        "address_road": "Busan Harbor-ro 22",
        "address_detail": "2207",
        "deposit": 10000000,
        "rent": 650000,
        "memo": "[seed] officetel monthly rent scenario",
        "image_url": None,
    },
    {
        "key": "villa_kakao",
        "user_key": "kakao_user",
        "type_code": PropertyTypeEnum.VILLA,
        "name": "Seed Villa Nest",
        "address_road": "Incheon Villa-gil 17",
        "address_detail": "B-302",
        "deposit": 80000000,
        "rent": 450000,
        "memo": "[seed] villa caution scenario",
        "image_url": None,
    },
    {
        "key": "detached_admin",
        "user_key": "admin_user",
        "type_code": PropertyTypeEnum.DETACHED,
        "name": "Seed Detached Nest",
        "address_road": "Jeju Field-ro 8",
        "address_detail": None,
        "deposit": 150000000,
        "rent": 0,
        "memo": "[seed] detached critical scenario",
        "image_url": None,
    },
    {
        "key": "multi_family_naver",
        "user_key": "naver_user",
        "type_code": PropertyTypeEnum.MULTI_FAMILY,
        "name": "Seed Multi Family Nest",
        "address_road": "Daejeon Family-ro 44",
        "address_detail": "2F",
        "deposit": 50000000,
        "rent": 350000,
        "memo": "[seed] multi family mixed scenario",
        "image_url": None,
    },
]
NEST_TYPE_BY_KEY = {spec["key"]: spec["type_code"] for spec in NEST_SPECS}

ISSUE_SPECS = [
    {
        "title": "Seed bug report",
        "user_key": "local_user",
        "type": IssueTypeEnum.BUG,
        "content": "Seeded issue for QA smoke testing.",
    },
    {
        "title": "Seed feature request",
        "user_key": "admin_user",
        "type": IssueTypeEnum.FEATURE,
        "content": "Seeded feature request for admin dashboard review.",
    },
    {
        "title": "Seed QnA ticket",
        "user_key": "google_user",
        "type": IssueTypeEnum.QNA,
        "content": "Seeded QnA item for support workflow checks.",
    },
]

CHECKED_ITEM_KEYS_BY_NEST = {
    "apartment_local": {
        "verify_identity",
        "match_address",
        "review_contract_terms",
        "review_public_docs",
    },
    "officetel_google": {
        "verify_identity",
        "match_address",
    },
    "villa_kakao": {
        "verify_identity",
        "review_contract_terms",
    },
    "detached_admin": {
        "verify_identity",
        "match_address",
        "archive_final_docs",
    },
    "multi_family_naver": {
        "verify_identity",
        "review_public_docs",
        "collect_move_in_evidence",
    },
}

FILE_SPECS = [
    {
        "key": "apartment_registry",
        "nest_key": "apartment_local",
        "document_type": DocumentTypeEnum.REGISTRY,
        "s3_url": "seed/apartment/registry.pdf",
        "ocr_text": {
            "pages": [
                {"page": 1, "text": "Seed registry extract for apartment_local."}
            ]
        },
    },
    {
        "key": "apartment_ledger",
        "nest_key": "apartment_local",
        "document_type": DocumentTypeEnum.LEDGER,
        "s3_url": "seed/apartment/ledger.pdf",
        "ocr_text": {
            "pages": [{"page": 1, "text": "Seed ledger extract for apartment_local."}]
        },
    },
    {
        "key": "apartment_contract",
        "nest_key": "apartment_local",
        "document_type": DocumentTypeEnum.CONTRACT,
        "s3_url": "seed/apartment/contract.pdf",
        "ocr_text": {
            "pages": [{"page": 1, "text": "Seed contract extract for apartment_local."}]
        },
    },
    {
        "key": "officetel_ledger",
        "nest_key": "officetel_google",
        "document_type": DocumentTypeEnum.LEDGER,
        "s3_url": "seed/officetel/ledger.pdf",
        "ocr_text": {
            "pages": [{"page": 1, "text": "Seed ledger extract for officetel_google."}]
        },
    },
    {
        "key": "villa_registry",
        "nest_key": "villa_kakao",
        "document_type": DocumentTypeEnum.REGISTRY,
        "s3_url": "seed/villa/registry.pdf",
        "ocr_text": {
            "pages": [{"page": 1, "text": "Seed registry extract for villa_kakao."}]
        },
    },
]

ISSUANCE_TASK_SPECS = [
    {
        "celery_task_id": "seed-registry-success-apartment",
        "nest_key": "apartment_local",
        "document_type": DocumentTypeEnum.REGISTRY,
        "status": TaskStatusEnum.SUCCESS,
        "file_key": "apartment_registry",
        "error_code": None,
    },
    {
        "celery_task_id": "seed-ledger-success-apartment",
        "nest_key": "apartment_local",
        "document_type": DocumentTypeEnum.LEDGER,
        "status": TaskStatusEnum.SUCCESS,
        "file_key": "apartment_ledger",
        "error_code": None,
    },
    {
        "celery_task_id": "seed-registry-failed-villa",
        "nest_key": "villa_kakao",
        "document_type": DocumentTypeEnum.REGISTRY,
        "status": TaskStatusEnum.FAILED,
        "file_key": None,
        "error_code": IssuanceErrorCodeEnum.UNKNOWN,
    },
    {
        "celery_task_id": "seed-ledger-pending-officetel",
        "nest_key": "officetel_google",
        "document_type": DocumentTypeEnum.LEDGER,
        "status": TaskStatusEnum.PENDING,
        "file_key": None,
        "error_code": None,
    },
    {
        "celery_task_id": "seed-registry-processing-multifamily",
        "nest_key": "multi_family_naver",
        "document_type": DocumentTypeEnum.REGISTRY,
        "status": TaskStatusEnum.PROCESSING,
        "file_key": None,
        "error_code": None,
    },
]

REPORT_SPECS = [
    {
        "file_key": "apartment_registry",
        "nest_key": "apartment_local",
        "ai_model": "seed-llm-v1",
        "summary": "No critical ownership mismatch was detected.",
        "input_snapshot": {
            "document_type": "REGISTRY",
            "source": "seed",
            "document_key": "apartment_registry",
        },
        "output_report": {
            "risk_level": "SAFE",
            "highlights": ["Owner name matches the seeded tenant flow."],
        },
    },
    {
        "file_key": "apartment_contract",
        "nest_key": "apartment_local",
        "ai_model": "seed-llm-v1",
        "summary": "Contract clauses are present in the seeded snapshot.",
        "input_snapshot": {
            "document_type": "CONTRACT",
            "source": "seed",
            "document_key": "apartment_contract",
        },
        "output_report": {
            "risk_level": "CAUTION",
            "highlights": ["Review special clauses before final sign-off."],
        },
    },
    {
        "file_key": "officetel_ledger",
        "nest_key": "officetel_google",
        "ai_model": "seed-llm-v1",
        "summary": "Ledger data is available for the officetel sample.",
        "input_snapshot": {
            "document_type": "LEDGER",
            "source": "seed",
            "document_key": "officetel_ledger",
        },
        "output_report": {
            "risk_level": "SAFE",
            "highlights": ["Usage data matches the seeded officetel sample."],
        },
    },
]

TRADE_PRICE_SPECS = [
    {
        "nest_key": "apartment_local",
        "housing_type": PropertyTypeEnum.APARTMENT,
        "sido": "Seoul",
        "sigungu": "Gangnam",
        "bjdong": "Demo-dong",
        "bonbun": "101",
        "bubun": "0",
        "road_address": "Seoul Demo-ro 101",
        "jibun_address": "Seoul Demo-dong 101",
        "pnu_code": "1100000000000000001",
        "building_name": "Seed Apartment",
        "exclusive_area": 84.97,
        "land_share": 12.12,
        "total_floor_area": None,
        "land_area": None,
        "floor": 12,
        "dong": "101",
        "ho": "1203",
        "trade_price": 500000000,
        "trade_date": date(2025, 11, 1),
        "building_age": 12,
    },
    {
        "nest_key": "officetel_google",
        "housing_type": PropertyTypeEnum.OFFICETEL,
        "sido": "Busan",
        "sigungu": "Haeundae",
        "bjdong": "Harbor-dong",
        "bonbun": "22",
        "bubun": "0",
        "road_address": "Busan Harbor-ro 22",
        "jibun_address": "Busan Harbor-dong 22",
        "pnu_code": "1100000000000000002",
        "building_name": "Seed Officetel",
        "exclusive_area": 29.84,
        "land_share": 4.12,
        "total_floor_area": None,
        "land_area": None,
        "floor": 22,
        "dong": "1",
        "ho": "2207",
        "trade_price": 95000000,
        "trade_date": date(2025, 10, 15),
        "building_age": 7,
    },
    {
        "nest_key": "villa_kakao",
        "housing_type": PropertyTypeEnum.VILLA,
        "sido": "Incheon",
        "sigungu": "Namdong",
        "bjdong": "Villa-dong",
        "bonbun": "17",
        "bubun": "2",
        "road_address": "Incheon Villa-gil 17",
        "jibun_address": "Incheon Villa-dong 17-2",
        "pnu_code": "1100000000000000003",
        "building_name": "Seed Villa",
        "exclusive_area": 59.21,
        "land_share": 18.4,
        "total_floor_area": None,
        "land_area": None,
        "floor": 3,
        "dong": "B",
        "ho": "302",
        "trade_price": 90000000,
        "trade_date": date(2025, 9, 20),
        "building_age": 18,
    },
    {
        "nest_key": "detached_admin",
        "housing_type": PropertyTypeEnum.DETACHED,
        "sido": "Jeju",
        "sigungu": "Jeju-si",
        "bjdong": "Field-dong",
        "bonbun": "8",
        "bubun": "0",
        "road_address": "Jeju Field-ro 8",
        "jibun_address": "Jeju Field-dong 8",
        "pnu_code": "1100000000000000004",
        "building_name": "Seed Detached House",
        "exclusive_area": 98.5,
        "land_share": None,
        "total_floor_area": 98.5,
        "land_area": 165.0,
        "floor": 1,
        "dong": None,
        "ho": None,
        "trade_price": 140000000,
        "trade_date": date(2025, 8, 5),
        "building_age": 25,
    },
    {
        "nest_key": "multi_family_naver",
        "housing_type": PropertyTypeEnum.MULTI_FAMILY,
        "sido": "Daejeon",
        "sigungu": "Yuseong",
        "bjdong": "Family-dong",
        "bonbun": "44",
        "bubun": "0",
        "road_address": "Daejeon Family-ro 44",
        "jibun_address": "Daejeon Family-dong 44",
        "pnu_code": "1100000000000000005",
        "building_name": "Seed Multi Family",
        "exclusive_area": 41.12,
        "land_share": 11.0,
        "total_floor_area": None,
        "land_area": None,
        "floor": 2,
        "dong": "A",
        "ho": "201",
        "trade_price": 70000000,
        "trade_date": date(2025, 7, 12),
        "building_age": 11,
    },
]

RISK_REPORT_SPECS = [
    {
        "nest_key": "apartment_local",
        "estimated_price": 500000000,
        "price_source": "seeded_demo",
        "price_rank_used": 1,
    },
    {
        "nest_key": "officetel_google",
        "estimated_price": 95000000,
        "price_source": "seeded_demo",
        "price_rank_used": 2,
    },
    {
        "nest_key": "villa_kakao",
        "estimated_price": 90000000,
        "price_source": "seeded_demo",
        "price_rank_used": 3,
    },
    {
        "nest_key": "detached_admin",
        "estimated_price": 140000000,
        "price_source": "seeded_demo",
        "price_rank_used": 4,
    },
    {
        "nest_key": "multi_family_naver",
        "estimated_price": 70000000,
        "price_source": "seeded_demo",
        "price_rank_used": 5,
    },
]


async def upsert_instance(
    session: AsyncSession,
    model: type[Any],
    lookup: dict[str, Any],
    values: dict[str, Any],
) -> tuple[Any, bool]:
    result = await session.execute(select(model).filter_by(**lookup))
    instance = result.scalar_one_or_none()
    created = instance is None

    if instance is None:
        instance = model(**lookup, **values)
        session.add(instance)
    else:
        for key, value in values.items():
            setattr(instance, key, value)

    await session.flush()
    return instance, created


def record_counter(counters: Counter[str], name: str, created: bool) -> None:
    suffix = "created" if created else "updated"
    counters[f"{name}_{suffix}"] += 1


def describe_risk(gap_ratio: float) -> tuple[RiskLevelEnum, str, bool, dict[str, Any] | None]:
    if gap_ratio >= 30:
        return (
            RiskLevelEnum.SAFE,
            "Deposit is well below the estimated market price.",
            True,
            None,
        )
    if gap_ratio >= 20:
        return (
            RiskLevelEnum.CAUTION,
            "Gap is acceptable but should still be reviewed carefully.",
            True,
            None,
        )
    if gap_ratio > 0:
        return (
            RiskLevelEnum.DANGER,
            "Deposit is close to the estimated market price.",
            False,
            {
                "reasons": [
                    {
                        "code": "LOW_GAP_RATIO",
                        "message": "Gap ratio is under 20 percent.",
                    }
                ]
            },
        )
    return (
        RiskLevelEnum.CRITICAL,
        "Deposit is at or above the estimated market price.",
        False,
        {
            "reasons": [
                {
                    "code": "NEGATIVE_GAP",
                    "message": "Estimated price does not cover the deposit.",
                }
            ]
        },
    )


async def seed_property_types(
    session: AsyncSession, counters: Counter[str]
) -> dict[PropertyTypeEnum, PropertyType]:
    property_types: dict[PropertyTypeEnum, PropertyType] = {}
    for code, name in PROPERTY_TYPE_LABELS.items():
        instance, created = await upsert_instance(
            session,
            PropertyType,
            {"code": code},
            {"name": name},
        )
        property_types[code] = instance
        record_counter(counters, "property_type", created)
    return property_types


async def seed_checklist_items(
    session: AsyncSession, counters: Counter[str]
) -> dict[str, ChecklistItem]:
    checklist_items: dict[str, ChecklistItem] = {}
    for spec in CHECKLIST_ITEM_SPECS:
        instance, created = await upsert_instance(
            session,
            ChecklistItem,
            {"title": spec["title"]},
            {
                "stage": spec["stage"],
                "content": spec["content"],
                "priority": spec["priority"],
            },
        )
        checklist_items[spec["key"]] = instance
        record_counter(counters, "checklist_item", created)
    return checklist_items


async def seed_type_item_mappings(
    session: AsyncSession,
    counters: Counter[str],
    property_types: dict[PropertyTypeEnum, PropertyType],
    checklist_items: dict[str, ChecklistItem],
) -> None:
    for property_type in property_types.values():
        for checklist_item in checklist_items.values():
            _, created = await upsert_instance(
                session,
                TypeItemMapping,
                {"type_id": property_type.id, "item_id": checklist_item.id},
                {},
            )
            record_counter(counters, "type_item_mapping", created)


async def seed_users(
    session: AsyncSession, counters: Counter[str]
) -> dict[str, User]:
    users: dict[str, User] = {}
    for spec in USER_SPECS:
        password = get_password_hash(spec["password"]) if spec["password"] else None
        instance, created = await upsert_instance(
            session,
            User,
            {"email": spec["email"]},
            {
                "password": password,
                "nickname": spec["nickname"],
                "provider": spec["provider"],
                "role": spec["role"],
                "social_id": spec["social_id"],
                "profile_url": spec["profile_url"],
            },
        )
        users[spec["key"]] = instance
        record_counter(counters, "user", created)
    return users


async def seed_nests(
    session: AsyncSession,
    counters: Counter[str],
    users: dict[str, User],
    property_types: dict[PropertyTypeEnum, PropertyType],
) -> dict[str, Nest]:
    nests: dict[str, Nest] = {}
    for spec in NEST_SPECS:
        instance, created = await upsert_instance(
            session,
            Nest,
            {"name": spec["name"]},
            {
                "user_id": users[spec["user_key"]].id,
                "type_id": property_types[spec["type_code"]].id,
                "address_road": spec["address_road"],
                "address_detail": spec["address_detail"],
                "deposit": spec["deposit"],
                "rent": spec["rent"],
                "memo": spec["memo"],
                "image_url": spec["image_url"],
            },
        )
        nests[spec["key"]] = instance
        record_counter(counters, "nest", created)
    return nests


async def seed_issues(
    session: AsyncSession,
    counters: Counter[str],
    users: dict[str, User],
) -> None:
    for spec in ISSUE_SPECS:
        _, created = await upsert_instance(
            session,
            Issue,
            {"title": spec["title"]},
            {
                "user_id": users[spec["user_key"]].id,
                "type": spec["type"],
                "content": spec["content"],
            },
        )
        record_counter(counters, "issue", created)


async def seed_checklist_statuses(
    session: AsyncSession,
    counters: Counter[str],
    nests: dict[str, Nest],
    checklist_items: dict[str, ChecklistItem],
) -> None:
    for nest_key, nest in nests.items():
        checked_item_keys = CHECKED_ITEM_KEYS_BY_NEST.get(nest_key, set())
        for item_key, checklist_item in checklist_items.items():
            _, created = await upsert_instance(
                session,
                ChecklistStatus,
                {"nest_id": nest.id, "item_id": checklist_item.id},
                {"is_checked": item_key in checked_item_keys},
            )
            record_counter(counters, "checklist_status", created)


async def seed_files(
    session: AsyncSession,
    counters: Counter[str],
    nests: dict[str, Nest],
) -> dict[str, File]:
    files: dict[str, File] = {}
    for spec in FILE_SPECS:
        instance, created = await upsert_instance(
            session,
            File,
            {"s3_url": spec["s3_url"]},
            {
                "nest_id": nests[spec["nest_key"]].id,
                "document_type": spec["document_type"],
                "ocr_text": spec["ocr_text"],
            },
        )
        files[spec["key"]] = instance
        record_counter(counters, "file", created)
    return files


async def seed_issuance_tasks(
    session: AsyncSession,
    counters: Counter[str],
    nests: dict[str, Nest],
    files: dict[str, File],
) -> None:
    for spec in ISSUANCE_TASK_SPECS:
        file_id = files[spec["file_key"]].id if spec["file_key"] else None
        _, created = await upsert_instance(
            session,
            IssuanceTask,
            {"celery_task_id": spec["celery_task_id"]},
            {
                "nest_id": nests[spec["nest_key"]].id,
                "document_type": spec["document_type"],
                "status": spec["status"],
                "file_id": file_id,
                "error_code": spec["error_code"],
            },
        )
        record_counter(counters, "issuance_task", created)


async def seed_reports(
    session: AsyncSession,
    counters: Counter[str],
    nests: dict[str, Nest],
    files: dict[str, File],
) -> None:
    for spec in REPORT_SPECS:
        _, created = await upsert_instance(
            session,
            LLMReport,
            {"file_id": files[spec["file_key"]].id, "ai_model": spec["ai_model"]},
            {
                "nest_id": nests[spec["nest_key"]].id,
                "input_snapshot": spec["input_snapshot"],
                "output_report": spec["output_report"],
                "summary": spec["summary"],
            },
        )
        record_counter(counters, "llm_report", created)


async def seed_trade_prices(
    session: AsyncSession,
    counters: Counter[str],
    nests: dict[str, Nest],
) -> None:
    for spec in TRADE_PRICE_SPECS:
        trade_date = spec["trade_date"]
        lookup = {
            "housing_type": spec["housing_type"],
            "pnu_code": spec["pnu_code"],
            "building_name": spec["building_name"],
            "dong": spec["dong"],
            "ho": spec["ho"],
            "exclusive_area": spec["exclusive_area"],
            "trade_date": trade_date,
        }
        values = {
            "nest_id": nests[spec["nest_key"]].id,
            "sido": spec["sido"],
            "sigungu": spec["sigungu"],
            "bjdong": spec["bjdong"],
            "bonbun": spec["bonbun"],
            "bubun": spec["bubun"],
            "road_address": spec["road_address"],
            "jibun_address": spec["jibun_address"],
            "land_share": spec["land_share"],
            "total_floor_area": spec["total_floor_area"],
            "land_area": spec["land_area"],
            "floor": spec["floor"],
            "trade_price": spec["trade_price"],
            "trade_year": trade_date.year,
            "trade_month": trade_date.month,
            "building_age": spec["building_age"],
            "data_source": "seed",
        }
        _, created = await upsert_instance(session, TradePrice, lookup, values)
        record_counter(counters, "trade_price", created)


async def seed_risk_reports(
    session: AsyncSession,
    counters: Counter[str],
    nests: dict[str, Nest],
) -> None:
    for spec in RISK_REPORT_SPECS:
        nest = nests[spec["nest_key"]]
        estimated_price = spec["estimated_price"]
        deposit = nest.deposit or 0
        gap_amount = estimated_price - deposit
        gap_ratio = round((gap_amount / estimated_price) * 100, 2)
        risk_level, description, eligible, reasons = describe_risk(gap_ratio)

        _, created = await upsert_instance(
            session,
            UnderwaterRiskReport,
            {"nest_id": nest.id},
            {
                "housing_type": NEST_TYPE_BY_KEY[spec["nest_key"]],
                "address_road": nest.address_road,
                "deposit": deposit,
                "rent": nest.rent or 0,
                "estimated_price": estimated_price,
                "price_source": spec["price_source"],
                "price_rank_used": spec["price_rank_used"],
                "gap_amount": gap_amount,
                "gap_ratio": gap_ratio,
                "risk_level": risk_level,
                "risk_description": description,
                "insurance_eligible": eligible,
                "insurance_ineligible_reasons": reasons,
            },
        )
        record_counter(counters, "underwater_risk_report", created)


def print_summary(
    counters: Counter[str],
    users: dict[str, User],
    nests: dict[str, Nest],
) -> None:
    print("seed demo data completed")
    print("")
    print("summary:")
    for key in sorted(counters):
        print(f"  {key}={counters[key]}")

    print("")
    print("local accounts:")
    for spec in USER_SPECS:
        if spec["provider"] != ProviderEnum.LOCAL:
            continue
        user = users[spec["key"]]
        print(
            f"  email={user.email} password={spec['password']} role={user.role.value} user_id={user.id}"
        )

    print("")
    print("seed nests:")
    for nest_key, nest in nests.items():
        print(
            f"  key={nest_key} nest_id={nest.id} type={NEST_TYPE_BY_KEY[nest_key].value} "
            f"address={nest.address_road} detail={nest.address_detail}"
        )

SEED_USER_EMAIL = "seed-issuance@example.com"
SEED_USER_PASSWORD = "Test1234!"
SEED_USER_NICKNAME = "발급테스트둥지"
SEED_NEST_NAME = "발급테스트둥지"
SEED_NEST_ADDRESS_ROAD = "서울특별시 도봉구 마들로 696"
SEED_NEST_ADDRESS_DETAIL = "3층 303호"
SEED_NEST_MEMO = "발급 통합 테스트용 더미 데이터"


async def main() -> None:
<<<<<<< Updated upstream
    counters: Counter[str] = Counter()

    async with async_session_factory() as session:
        property_types = await seed_property_types(session, counters)
        checklist_items = await seed_checklist_items(session, counters)
        await seed_type_item_mappings(session, counters, property_types, checklist_items)
        users = await seed_users(session, counters)
        nests = await seed_nests(session, counters, users, property_types)
        await seed_issues(session, counters, users)
        await seed_checklist_statuses(session, counters, nests, checklist_items)
        files = await seed_files(session, counters, nests)
        await seed_issuance_tasks(session, counters, nests, files)
        await seed_reports(session, counters, nests, files)
        await seed_trade_prices(session, counters, nests)
        await seed_risk_reports(session, counters, nests)
        await session.commit()

    print_summary(counters, users, nests)
=======
    async with async_session_factory() as session:
        property_type_result = await session.execute(
            select(PropertyType).where(PropertyType.code == PropertyTypeEnum.APARTMENT)
        )
        property_type = property_type_result.scalar_one_or_none()

        if property_type is None:
            property_type = PropertyType(
                code=PropertyTypeEnum.APARTMENT,
                name="아파트",
            )
            session.add(property_type)
            await session.flush()
            property_type_action = "생성"
        else:
            property_type.name = "아파트"
            property_type_action = "갱신"

        user_result = await session.execute(
            select(User).where(User.email == SEED_USER_EMAIL)
        )
        user = user_result.scalar_one_or_none()

        if user is None:
            user = User(
                email=SEED_USER_EMAIL,
                password=get_password_hash(SEED_USER_PASSWORD),
                nickname=SEED_USER_NICKNAME,
                provider=ProviderEnum.LOCAL,
            )
            session.add(user)
            await session.flush()
            user_action = "생성"
        else:
            user.password = get_password_hash(SEED_USER_PASSWORD)
            user.nickname = SEED_USER_NICKNAME
            user.provider = ProviderEnum.LOCAL
            user_action = "갱신"

        nest_result = await session.execute(
            select(Nest)
            .where(
                Nest.user_id == user.id,
                Nest.name == SEED_NEST_NAME,
            )
            .order_by(Nest.created_at.asc())
        )
        nest = nest_result.scalars().first()

        if nest is None:
            nest = Nest(
                user_id=user.id,
                type_id=property_type.id,
                address_road=SEED_NEST_ADDRESS_ROAD,
                address_detail=SEED_NEST_ADDRESS_DETAIL,
                name=SEED_NEST_NAME,
                deposit=10000000,
                rent=500000,
                memo=SEED_NEST_MEMO,
            )
            session.add(nest)
            await session.flush()
            nest_action = "생성"
        else:
            nest.type_id = property_type.id
            nest.address_road = SEED_NEST_ADDRESS_ROAD
            nest.address_detail = SEED_NEST_ADDRESS_DETAIL
            nest.name = SEED_NEST_NAME
            nest.deposit = 10000000
            nest.rent = 500000
            nest.memo = SEED_NEST_MEMO
            nest_action = "갱신"

        await session.commit()

        print("발급 테스트용 더미 사용자와 둥지를 준비했습니다")
        print(f"주택유형={property_type_action}")
        print(f"사용자={user_action}")
        print(f"둥지={nest_action}")
        print(f"사용자_이메일={SEED_USER_EMAIL}")
        print(f"사용자_비밀번호={SEED_USER_PASSWORD}")
        print(f"사용자_ID={user.id}")
        print(f"둥지_ID={nest.id}")
        print(f"도로명주소={nest.address_road}")
        print(f"상세주소={nest.address_detail}")
>>>>>>> Stashed changes


if __name__ == "__main__":
    asyncio.run(main())
