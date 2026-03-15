import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from celery import shared_task, Task

from app.core.config import get_settings
from app.core.redis import get_redis_sync_client
from app.models import EmailPurposeEnum


class AuthTask(Task):
    """
    인증 관련 비동기 태스크의 기본 클래스입니다.

    Description:
        - 태스크 최종 실패 시 Redis에 적재된 인증 코드 및 Rate Limit 데이터를 정리합니다.
        - 모든 인증 관련 태스크는 이 클래스를 base로 사용합니다.
    """

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """
        태스크 최종 실패 시 호출되는 콜백입니다. (재시도 횟수 소진 후 호출)

        Input:
            exc: 발생한 예외 객체
            task_id (str): 실패한 태스크 ID
            args (tuple): 태스크 위치 인자
            kwargs (dict): 태스크 키워드 인자
            einfo: 예외 트레이스백 정보

        Output:
            None

        Description:
            - 발송 실패로 인해 사용자가 1분 동안 재시도하지 못하는 상황을 방지하기 위해
              Redis의 verify_key와 rate_limit_key를 삭제합니다.
        """
        email = kwargs.get("email")
        if not email and args:
            email = args[0]

        if email:
            redis = get_redis_sync_client()

            verify_key = f"auth:email_verify:{email}"
            reset_key = f"auth:password_reset:{email}"
            rate_limit_key = f"auth:rate_limit:email_send:{email}"

            with redis.pipeline() as pipe:
                pipe.delete(verify_key)
                pipe.delete(reset_key)
                pipe.delete(rate_limit_key)
                pipe.execute()

        # TODO: 실패 시 로그 기록 혹은 모니터링 시스템에 알림 전송


@shared_task(
    bind=True,
    base=AuthTask,
    autoretry_for=(smtplib.SMTPException, ConnectionError),
    max_retries=1,
    retry_backoff=True,
    name="auth.send_email_task",
)
def send_email_task(self, email: str, purpose: EmailPurposeEnum, payload: str) -> None:
    """
    이메일을 실제로 발송하는 비동기 태스크입니다.

    Input:
        email (str): 수신자 이메일 주소
        purpose (EmailPurposeEnum): 발송 목적
        payload (str): 인증 코드 또는 재설정 토큰

    Output:
        None

    Exception:
        - smtplib.SMTPException, ConnectionError: 발송 실패 시 autoretry 및 on_failure 메커니즘 가동

    Description:
        - SMTP를 통해 이메일을 전송합니다. Context Manager를 활용하여 예외 발생 시에도
        안전하게 서버 연결을 종료하며, 일시적 네트워크 장애 시 Celery가 1회 자동 재시도합니다.
    """
    settings = get_settings()

    if purpose == EmailPurposeEnum.SIGNUP:
        subject = "[둥지] 회원가입 이메일 인증 번호"
        content = f"인증 번호는 [{payload}] 입니다. 3분 이내에 입력해주세요."
    elif purpose == EmailPurposeEnum.PASSWORD_RESET:
        subject = "[둥지] 비밀번호 재설정 링크"
        content = f"비밀번호 재설정 토큰: {payload}"  # TODO: 실제로는 프론트엔드 URL과 조합된 링크

    msg = MIMEMultipart()
    msg["From"] = settings.SMTP_USER
    msg["To"] = email
    msg["Subject"] = subject
    msg.attach(MIMEText(content, "plain", "utf-8"))

    # 예외 발생 시 연결 자동 종료 및 re-raise 되어 Celery의 autoretry 메커니즘이 작동합니다.
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
        server.starttls()
        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.sendmail(settings.SMTP_USER, email, msg.as_string())
