from app.core.exceptions import NotFoundException


class ClauseTaskNotFoundException(NotFoundException):
    def __init__(self):
        super().__init__("독소조항 분석 작업을 찾을 수 없습니다.")
