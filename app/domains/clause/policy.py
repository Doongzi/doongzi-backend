"""특약 분석 입력 정규화 및 task 수명 주기 정책 모듈.

clause analyze API와 nest update API, 그리고 stale task sweeper(checklist/tasks.py)에서
공유하는 상수와 검증 로직을 한곳에 모아 정책 drift를 차단한다.
"""

from datetime import datetime, timedelta, timezone

from app.domains.clause.exceptions import ClauseInvalidInputException
from app.models.enums import TaskStatusEnum


MAX_CLAUSE_COUNT = 10
MAX_CLAUSE_TEXT_LENGTH = 500
PENDING_CLAUSE_TASK_TIMEOUT = timedelta(minutes=5)


def normalize_clause_texts(
    clauses: list[str],
    *,
    allow_empty: bool = False,
) -> list[str]:
    """특약 텍스트 배열을 정규화하고 입력 한도를 강제한다.

    Input:
        clauses (list[str]): 요청 스키마에서 받은 원본 특약 텍스트 배열
        allow_empty (bool): True이면 정규화 후 빈 배열을 허용한다

    Output:
        list[str]: trim + 빈 문자열 제거 + 첫 등장 기준 dedupe된 텍스트 배열

    Exception:
        ClauseInvalidInputException: 유효한 특약이 0개로 줄어들었거나,
            MAX_CLAUSE_COUNT를 초과했거나, 한 특약이 MAX_CLAUSE_TEXT_LENGTH를
            초과한 경우

    Description:
        - 모든 텍스트를 strip 후 빈 문자열은 조용히 drop한다.
        - 동일 텍스트가 여러 번 들어오면 첫 등장만 남기고 나머지를 drop한다.
        - 길이 검사는 trim 이후 수행한다.
        - 저장 API는 allow_empty=True, 분석 요청 API는 allow_empty=False로 호출한다.
    """
    normalized: list[str] = []
    seen: set[str] = set()

    for clause in clauses:
        clause_text = clause.strip()
        if not clause_text:
            continue
        if len(clause_text) > MAX_CLAUSE_TEXT_LENGTH:
            raise ClauseInvalidInputException(
                f"Each special clause must be {MAX_CLAUSE_TEXT_LENGTH} characters or fewer."
            )
        if clause_text in seen:
            continue
        seen.add(clause_text)
        normalized.append(clause_text)

    if not normalized and not allow_empty:
        raise ClauseInvalidInputException("At least one special clause is required.")
    if len(normalized) > MAX_CLAUSE_COUNT:
        raise ClauseInvalidInputException(
            f"No more than {MAX_CLAUSE_COUNT} special clauses are allowed."
        )

    return normalized


def normalize_clause_analysis_targets(
    clauses: list[str],
    saved_clauses: list[str] | None,
) -> tuple[list[str], list[str]]:
    """?ë¶¿ê»Œ ?ë±€ë¹Ÿ??Nest.clauses ?ì €ìž¥ê°’ê³¼ ê°™ì€ ?ë‚…ì ° gateë¡œ ?ë§žì¶˜ë‹¤.

    Input:
        clauses (list[str]): ?ë¶„ì„ ?ë¶¿ê»Œ ?ë±€ë¹Ÿ ?ë¿ë’ª??ï§â‘¸ì¤‰
        saved_clauses (list[str] | None): Nest.clauses?ì— ?ì €ìž¥ëœ ?ë±€ë¹Ÿ ?ë¿ë’ª??ï§â‘¸ì¤‰

    Output:
        tuple[list[str], list[str]]: ?ë¶„ì„?ìš© ?ì •ê·œí™” ?ë±€ë¹Ÿ, ?ì €ìž¥ê°’ ?ì •ê·œí™” ?ë±€ë¹Ÿ

    Exception:
        ClauseInvalidInputException: ?ë¶„ì„ ?ë¶¿ê»Œ??빈 값이거나, 저장된 Nest.clauses에 없는 특약을 요청한 경우

    Description:
        - `normalize_clause_texts`를 저장(`Nest.clauses`)과 분석(`ClauseTask.input_clause`)의 단일 정규화 gate로 사용한다.
        - 분석 API는 FE가 전체 목록을 PATCH한 뒤 새로 실행할 일부 clause만 보낼 수 있으므로, 저장 목록을 덮어쓰지 않고 부분집합 여부만 검증한다.
        - 이 검증으로 `Nest.clauses`와 `ClauseTask.input_clause` 키가 갈라져 latest lookup이 비는 흐름을 차단한다.
    """
    normalized_clauses = normalize_clause_texts(clauses)
    normalized_saved_clauses = normalize_clause_texts(
        saved_clauses or [],
        allow_empty=True,
    )
    saved_clause_set = set(normalized_saved_clauses)
    missing_clauses = [
        clause for clause in normalized_clauses if clause not in saved_clause_set
    ]

    if missing_clauses:
        raise ClauseInvalidInputException(
            "Special clauses must be saved on the nest before analysis."
        )

    return normalized_clauses, normalized_saved_clauses


def is_stale_pending_clause_task(
    status: TaskStatusEnum,
    created_at: datetime,
    now: datetime,
) -> bool:
    """PENDING 상태 특약 task가 stale timeout을 초과했는지 판정한다.

    Input:
        status (TaskStatusEnum): 검사 대상 task의 현재 status
        created_at (datetime): task 생성 시각 (naive면 UTC로 간주)
        now (datetime): 비교 기준 시각

    Output:
        bool: PENDING 상태이면서 PENDING_CLAUSE_TASK_TIMEOUT 이상 지났으면 True

    Description:
        - PENDING이 아닌 status는 stale 검사 대상이 아니므로 False를 반환한다.
        - DB에서 가져온 datetime이 naive인 경우를 대비해 UTC로 보정한다.
    """
    if status != TaskStatusEnum.PENDING:
        return False

    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    return now - created_at >= PENDING_CLAUSE_TASK_TIMEOUT
