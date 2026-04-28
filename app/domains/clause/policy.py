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
