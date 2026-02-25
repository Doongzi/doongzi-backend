from celery import Task


class AnalysisTask(Task):
    """
    문서 분석 태스크의 기본 클래스입니다.

    Input:
        없음

    Output:
        없음

    Exception:
        없음

    Description:
        - 태스크 실패 시 공통 후처리(로깅, DB 상태 업데이트 등)를 담당합니다.
        - 각 분석 태스크는 이 클래스를 base로 사용합니다.
    """

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """
        태스크 실패 시 호출되는 콜백입니다.

        Input:
            exc: 발생한 예외 객체
            task_id (str): 실패한 태스크 ID
            args (tuple): 태스크 위치 인자
            kwargs (dict): 태스크 키워드 인자
            einfo: 예외 트레이스백 정보

        Output:
            None

        Exception:
            없음

        Description:
            - TODO: DB의 분석 상태 필드를 FAILED로 업데이트하는 로직 추가 예정
        """
        pass
