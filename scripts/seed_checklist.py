"""
체크리스트 마스터 데이터 시드 스크립트

삽입 대상:
  1. PropertyType       - 주택 유형 5종
  2. ChecklistItem      - 마스터 체크리스트 항목 (CSV: references/checklist_items.csv)
  3. TypeItemMapping    - PropertyType × ChecklistItem N:N 연결 테이블

멱등성:
  - PropertyType   : code 기준 upsert
  - ChecklistItem  : title + stage 기준으로 이미 존재하면 건너뜀
  - TypeItemMapping: type_id + item_id 기준으로 이미 존재하면 건너뜀

실행:
  uv run python -m scripts.seed_checklist
"""

import asyncio
from dataclasses import dataclass, field
from sqlalchemy import select, tuple_

from app.db.session import async_session_factory
from app.models.checklist import ChecklistItem
from app.models.enums import PriorityEnum, PropertyTypeEnum, StageEnum
from app.models.nest import PropertyType, TypeItemMapping

# ---------------------------------------------------------------------------
# PropertyType 시드
# ---------------------------------------------------------------------------

PROPERTY_TYPE_SEEDS: list[tuple[PropertyTypeEnum, str]] = [
    (PropertyTypeEnum.APARTMENT, "아파트"),
    (PropertyTypeEnum.OFFICETEL, "오피스텔"),
    (PropertyTypeEnum.VILLA, "연립다세대"),
    (PropertyTypeEnum.DETACHED, "단독"),
    (PropertyTypeEnum.MULTI_FAMILY, "다가구"),
]

# ---------------------------------------------------------------------------
# ChecklistItem 시드
# ---------------------------------------------------------------------------


@dataclass
class ItemSeed:
    key: str  # 논리 키 — applies_to 등 참조용, DB 미저장
    stage: StageEnum
    title: str
    priority: PriorityEnum
    is_mvp: bool
    is_group: bool = False
    parent_key: str | None = None
    applies_to: list[PropertyTypeEnum] | None = None  # None = 전체 주택 유형
    what_is_it: str = ""
    why_do_it: str = ""
    additional_note: str | None = None
    buttons: list[dict] = field(default_factory=list)
    related_documents: list[str] = field(default_factory=list)

    @property
    def content(self) -> dict:
        data: dict = {
            "is_group": self.is_group,
            "is_mvp": self.is_mvp,
            "parent_key": self.parent_key,
        }
        if self.what_is_it:
            data["what_is_it"] = self.what_is_it
        if self.why_do_it:
            data["why_do_it"] = self.why_do_it
        if self.additional_note:
            data["additional_note"] = self.additional_note
        if self.buttons:
            data["buttons"] = self.buttons
        if self.related_documents:
            data["related_documents"] = self.related_documents
        return data


ITEM_SEEDS: list[ItemSeed] = [
    ItemSeed(
        key="insurance_check_dagagu",
        stage=StageEnum.PRE,
        title="다가구 주택 보증보험 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        applies_to=[PropertyTypeEnum.MULTI_FAMILY],  # 다가구
        what_is_it=(
            "다가구 주택은 한 건물 안에 여러 세대가 살고 있어서, 내 보증금 외에 이미 다른 세입자들의 "
            "보증금이 쌓여 있어요. 보증보험 가입 가능 여부를 확인하려면 건물 전체에 얼마만큼의 보증금과 "
            "대출이 쌓여 있는지 먼저 파악해야 해요."
        ),
        
        #다가구 주택의 보증보험 가입 가능 여부를 확인하기 위해서 내 보증금 외에 건물 내 다른
        #세입자들의 보증금과 대출이 얼만큼 쌓여있는지 파악하는 거에요.
        
        why_do_it=(
            "다가구는 등기부 하나로 전체 건물이 묶여 있어서, 선순위 세입자들의 보증금이 많으면 내 "
            "보증금이 뒤로 밀릴 수 있어요. 보증보험 가입 가능 여부를 미리 확인해서 내 보증금 안전 "
            "여부를 판단하세요."
        ),
        # 다가구 주택은 한 건물 안에 여러 세대가 살고 있어서 등기부 하나로 전체 건물이
        # 묶여 있어요. 때문에 선순위 세입자들의 보증금이 많으면 내 보증금이 뒤로 밀릴 수 있어요.
        # 내 보증금 안전 여부 판단을 위해 보증보험 가입 가능 여부를 미리 확인해야 해요.

        related_documents=["건축물대장", "등기부등본", "선순위임차목록", "실거래가"],
        buttons=[
            {
                "label": "HUG 전세보증금반환보증",
                "url": "https://www.khug.or.kr/hug/web/ig/dr/igdr000001.jsp",
                "type": "secondary",
            },
            {
                "label": "SGI 전세금보장신용보험",
                "url": "https://www.sgic.co.kr/biz/ccp/index.html?p=CCPPRD040301F01",
                "type": "secondary",
            },
            {
                "label": "HF 전세보증금반환보험",
                "url": "https://www.hf.go.kr/ko/sub02/sub02_05_06.do",
                "type": "secondary",
            },
            {
                "label": "보증보험 가입 가능 여부 확인",
                "type": "primary",
                "action_id": "insurance",
            },
        ],
    ),
    ItemSeed(
        key="insurance_check_others",
        stage=StageEnum.PRE,
        title="아파트·오피스텔·연립다세대·단독주택 보증보험 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        applies_to=[
            PropertyTypeEnum.APARTMENT,
            PropertyTypeEnum.OFFICETEL,
            PropertyTypeEnum.VILLA,
            PropertyTypeEnum.DETACHED,
        ],  # 아파트·오피스텔·연립다세대·단독주택
        what_is_it=(
            "아파트·오피스텔·연립다세대·단독 주택은 각 세대별로 등기부가 나뉘어 있어서, 다가구에 비해 "
            "선순위 보증금 파악이 비교적 단순해요. 내 보증금, 집주인이 이 집을 담보로 은행에서 빌린 돈"
            "(근저당권 채권최고액), 그리고 실거래가(시세)를 비교해서 보증보험 가입 여부를 확인하면 돼요."
        ),
        # 아파트·오피스텔·연립다세대·단독 주택의 보증 보험 가입 여부를 확인하기 위해서 내 보증금, 집주인이
        # 이 집을 담보로 은행에서 빌린 돈(근저당권 채권최고액), 그리고 실거래가(시세)를 비교하는 거에요.
        why_do_it=(
            "특히 연립다세대(빌라)나 오피스텔의 경우, 전세금이 나라에서 정한 집값(공시가격)의 126%를 초과하면 "
            "보증보험 가입이 아예 불가능해요. 따라서 계약 전 중개사에게 126% 충족 여부를 명확히 요구해야만 "
            "안전하게 내 돈을 지킬 수 있습니다."
        ),
        # 특히 연립다세대(빌라)나 오피스텔의 경우, 전세금이 나라에서 정한 집값(공시가격)의 126%를 초과하면
        # 보증보험 가입이 아예 불가능해요. 따라서 계약 전 중개사에게 126% 충족 여부를 명확히 요구해야만
        # 안전하게 내 돈을 지킬 수 있어요. 보증 보험 가입 여부를 통해 미리 파악할 수 있어요. 
        related_documents=["건축물대장", "등기부등본", "실거래가"],
        buttons=[
            {
                "label": "HUG 전세보증금반환보증",
                "url": "https://www.khug.or.kr/hug/web/ig/dr/igdr000001.jsp",
                "type": "secondary",
            },
            {
                "label": "SGI 전세금보장신용보험",
                "url": "https://www.sgic.co.kr/biz/ccp/index.html?p=CCPPRD040301F01",
                "type": "secondary",
            },
            {
                "label": "HF 전세보증금반환보험",
                "url": "https://www.hf.go.kr/ko/sub02/sub02_05_06.do",
                "type": "secondary",
            },
            {
                "label": "보증보험 가입 가능 여부 확인",
                "type": "primary",
                "action_id": "insurance",
            },
        ],
    ),
    ItemSeed(
        key="registry_issue",
        stage=StageEnum.PRE,
        title="등기부등본 발급하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        what_is_it=(
            "이 집의 소유자가 누구인지, 빚이 얼마나 있는지, 다른 사람의 권리는 없는지 등 집에 대한 "
            "모든 법적 정보가 담긴 '부동산 신분증' 같은 서류예요. 인터넷(대법원 인터넷등기소)이나 "
            "주민센터에서 발급받을 수 있어요."
        ), 
        # 등기부등본을 발급받는 거에요 인터넷(대법원 인터넷등기소)이나 주민센터에서 발급받을 수 있어요
        why_do_it=(
            "전세 계약 전에 등기부등본을 확인하지 않으면, 이미 빚이 잔뜩 있는 집에 전세금을 넣는 "
            "위험한 상황이 생길 수 있어요. 집의 법적 상태를 아는 것이 안전한 전세의 첫걸음이에요."
        ),
        # 등기부등본은 '부동산 신분증' 같은 서류에요. 전세 계약 전에 등기부등본을 확인하지 않으면, 
        # 이미 빚이 잔뜩 있는 집에 전세금을 넣는 위험한 상황이 생길 수 있어요. 집의 법적 상태를
        # 아는 것이 안전한 전세의 첫걸음이에요.
        additional_note=(
            "발급 비용은 한 건당 1,000원이며, 계약 직전과 잔금 지급 전 두 번 발급하는 걸 권장해요."
        ),
        buttons=[
            {
                "label": "등기부등본 발급하러가기",
                "url": "https://www.iros.go.kr/index.jsp",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="registry_analyze",
        stage=StageEnum.PRE,
        title="등기부등본 분석하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        is_group=True,
        what_is_it=(
            "발급받은 등기부등본에서 이 집이 안전한지 확인하는 단계예요. 집에 설정된 대출(근저당권 채권최고액), "
            "다른 사람의 권리, 집주인 정보 등을 꼼꼼히 살펴보는 거예요."
        ),
        # 발급받은 등기부등본에서 이 집의 소유자가 누구인지, 빚이 얼마나 있는지, 다른 사람의 권리는 없는지 등
        # 집에 대한 모든 법적 정보를 꼼꼼히 살펴보는 거예요.
        why_do_it=(
            "눈에 보이지 않는 위험이 등기부에 숨어있어요. 분석하지 않고 계약했다가 집이 경매로 "
            "넘어가면 전세금을 한 푼도 못 돌려받을 수 있어요."
        ),
        # 등기부등본에는 눈에 보이지 않는 위험이 숨어있어요. 이를 확인하지 않고 계약했다가 집이
        # 경매로 넘어가면 전세금을 한 푼도 못 돌려받을 수 있어요.
        buttons=[
            {
                "label": "등기부등본 발급하러가기",
                "url": "https://www.iros.go.kr/index.jsp",
                "type": "secondary",
            },
            {
                "label": "등기부등본 분석하러가기",
                "type": "primary",
                "action_id": "registry",
            },
        ],
    ),
    ItemSeed(
        key="registry_analyze_trust",
        stage=StageEnum.PRE,
        title="신탁 등기 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        parent_key="registry_analyze",
        what_is_it=(
            "등기부에 '신탁'이라는 단어가 보인다면, 겉보기 집주인이 아니라 신탁회사가 이 집의 실제 "
            "권한을 갖고 있는 상태예요. 이 경우 겉보기 집주인과만 계약하면 계약이 통째로 무효가 될 수 있어요."
        ),
        # 이 집의 실제 권한이 겉보기 집주인인지 신탁회사인지 확인하기 위해서 등기부에 '신탁'이라는 단어가
        # 있는지 확인하는 거예요.
        why_do_it=(
            "단순히 동의서를 보는 것으로 끝나면 안 됩니다. 진짜 소유자인 신탁회사와 원래 집주인(위탁자)을 "
            "공동 임대인으로 계약서에 올리거나, 계약금과 보증금을 반드시 '신탁회사 이름으로 된 계좌'에 직접 "
            "송금해야만 보증금을 잃지 않습니다."
        ),
        # 진짜 소유자인 신탁회사와 원래 집주인(위탁자)을 공동 임대인으로 계약서에 올리거나, 계약금과 보증금을 반드시
        # '신탁회사 이름으로 된 계좌'에 직접 송금해야만 보증금을 잃지 않습니다. 겉보기 집주인과만 계약하면
        # 계약이 통째로 무효가 될 수 있어요.
        additional_note=(
            "신탁 등기가 확인됐다면 주민센터에서 '신탁원부(숨겨진 진짜 계약 조건이 적힌 문서)'를 발급받아 "
            "임대 권한에 대한 조건을 반드시 확인하세요."
        ),
        related_documents=["등기부등본", "신탁원부"],
    ),
    ItemSeed(
        key="registry_analyze_landlord",
        stage=StageEnum.PRE,
        title="집주인 소유권 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        parent_key="registry_analyze",
        what_is_it=(
            "등기부에 기재된 소유자가 집주인 본인인지, 소유자가 몇 명인지 확인하는 단계예요. "
            "여러 명이 함께 소유한 집(공유 주택)이라면 원칙적으로 모든 소유자와 계약해야 해요."
        ),
        # 등기부에 기재된 소유자가 집주인 본인이 맞는지 그리고 소유자가 여러명인지 확인하는 단계에요.
        why_do_it=(
            "실제 집주인이 아닌 사람과 계약하면 계약이 무효가 되고 보증금을 돌려받기 어려워요. "
            "공유 주택은 모든 소유자의 동의 없이 계약하면 법적 효력이 없을 수 있어요."
        ),
        # 실제 집주인이 아닌 사람과 계약하면 계약이 무효가 되고 보증금을 돌려받기 어려워요.
        # 여러 명이 함께 소유한 공유 주택은 모든 소유자의 동의 없이 계약하면 법적 효력이 없을 수 있어요.
        buttons=[
            {
                "label": "등기부등본 분석하러가기",
                "type": "primary",
                "action_id": "registry",
            },
        ],
    ),
    ItemSeed(
        key="empty_jeonse_dagagu",
        stage=StageEnum.PRE,
        title="다가구 주택 깡통전세 분석",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        applies_to=[PropertyTypeEnum.MULTI_FAMILY],
        what_is_it=(
            "다가구 주택은 건물 전체가 묶여 있어, 나보다 앞선 세입자들의 돈(선순위 보증금) 합계가 "
            "집값을 초과하면 위험해요. 2024년 7월부터 공인중개사에게 다가구 선순위 보증금 총액과 "
            "체납 사실을 설명할 법적 의무가 생겼으니, 당당하게 설명을 요구하세요."
        ),
        # 다가구 주택이기 때문에 세입자들의 돈(선순위 보증금) 합계가 집값을 초과하는지 등을 통해
        # 깡통전세 위험성을 확인하는 거예요. 2024년 7월부터 공인중개사에게 다가구 선순위 보증금 총액과
        # 체납 사실을 설명할 법적 의무가 생겼으니, 당당하게 설명을 요구하세요.
        why_do_it=(
            "다가구는 경매로 넘어가면 낙찰 대금 하나를 두고 선순위 세입자들부터 순차적으로 돈을 나눠 "
            "가집니다. 앞선 세입자의 보증금이 많으면 내 차례가 왔을 때 돌려받을 돈이 0원일 수 있어요."
        ),
        # 다가구는 경매로 넘어가면 낙찰 대금 하나를 두고 선순위 세입자들부터 순차적으로 돈을 나눠 
        # 가지기 때문에 나보다 앞선 세입자들의 돈(선순위 보증금) 합계가 집값을 초과하면 위험해요.
        # 앞선 세입자의 보증금이 많으면 내 차례가 왔을 때 돌려받을 돈이 0원일 수 있어요.
        related_documents=["등기부등본", "선순위임차목록", "실거래가"],
        buttons=[
            {
                "label": "국토교통부 전월세 실거래가 조회",
                "url": "https://rt.molit.go.kr/pt/gis/gis.do?srhThingSecd=A&mobileAt=",
                "type": "secondary",
            },
            {"label": "선순위임차목록 확인 (주민센터)", "type": "secondary"},
            {"label": "깡통전세 위험도 분석", "type": "primary", "action_id": "risk"},
        ],
    ),
    ItemSeed(
        key="empty_jeonse_yeonlip",
        stage=StageEnum.PRE,
        title="연립다세대·단독주택 깡통전세 분석하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        applies_to=[PropertyTypeEnum.VILLA, PropertyTypeEnum.DETACHED],
        what_is_it=(
            "연립·다세대 주택은 세대별로 등기부가 나뉘어 있어서 다가구보다 파악이 쉬워요. "
            "이 집의 등기부상 대출(근저당권 채권최고액)과 내 전세금의 합계를 이 집의 실거래가(시세)와 "
            "비교해서 위험도를 판단해요."
        ),
        # 등기부상 대출(근저당권 채권최고액)과 내 전세금의 합계를 이 집의 실거래가(시세)와 비교해서
        # 깡통전세 위험성을 확인하는 거예요. 
        why_do_it=(
            "연립·다세대도 시세 하락이나 집주인 대출이 많으면 전세금을 돌려받지 못할 수 있어요. "
            "특히 신축 빌라는 시세 파악이 어려워 더욱 주의해야 해요."
        ),
        # 시세 하락이나 집주인 대출이 많으면 전세금을 돌려받지 못할 수 있어요. 특히 신축 빌라는 
        # 시세 파악이 어려워 더욱 주의해야 해요.
        related_documents=["등기부등본", "실거래가"],
        buttons=[
            {
                "label": "국토교통부 전월세 실거래가 조회",
                "url": "https://rt.molit.go.kr/pt/gis/gis.do?srhThingSecd=A&mobileAt=",
                "type": "secondary",
            },
            {"label": "깡통전세 위험도 분석", "type": "primary", "action_id": "risk"},
        ],
    ),
    ItemSeed(
        key="empty_jeonse_apt_office",
        stage=StageEnum.PRE,
        title="아파트·오피스텔 깡통전세 분석",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        applies_to=[PropertyTypeEnum.APARTMENT, PropertyTypeEnum.OFFICETEL],
        what_is_it=(
            "아파트와 오피스텔은 실거래가 공개가 잘 되어 있어서 시세 파악이 비교적 쉬워요. "
            "국토교통부 실거래가 시스템에서 이 집의 최근 거래가를 확인하고, "
            "내 전세금 + 등기부상 대출 합계가 그 금액보다 낮은지 확인하면 돼요."
        ),
        # 국토교통부 실거래가 시스템에서 아파트와 오피스텔의 최근 거래가를 확인하고,
        # 내 전세금 + 등기부상 대출 합계가 그 금액보다 낮은지 확인하는 거예요.
        why_do_it=(
            "전세가율(전세금÷매매가)이 높을수록 집값이 떨어졌을 때 보증금을 못 돌려받을 위험이 "
            "커져요. 보통 전세가율 80% 이상이면 위험 신호로 봐요."
        ),
        # 전세가율(전세금÷매매가)이 높을수록 집값이 떨어졌을 때 보증금을 못 돌려받을 위험이
        # 커져요. 보통 전세가율 80% 이상이면 위험 신호로 봐요.
        related_documents=["등기부등본", "실거래가"],
        buttons=[
            {
                "label": "국토교통부 실거래가 조회",
                "url": "https://rt.molit.go.kr/pt/gis/gis.do?srhThingSecd=A&mobileAt=",
                "type": "secondary",
            },
            {"label": "깡통전세 위험도 분석", "type": "primary", "action_id": "risk"},
        ],
    ),
    ItemSeed(
        key="illegal_building",
        stage=StageEnum.PRE,
        title="불법·위반 건축물 여부 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        is_group=True,
        what_is_it=(
            "이 집이 법적으로 주택으로 허가된 건물인지, 허가 없이 지은 불법 건축물은 아닌지 "
            "확인하는 단계예요. 건축물대장을 발급받아 건물 용도, 동·호수, 위반 여부 등을 살펴보는 거예요."
        ),
        why_do_it=(
            "불법·위반 건축물은 전입신고가 안 되는 경우가 있어요. 전입신고를 못 하면 "
            "주택임대차보호법의 보호를 받지 못해 보증금 보호가 안 될 수 있어요."
        ),
        buttons=[
            {
                "label": "건축물대장 분석하러가기",
                "type": "primary",
                "action_id": "building",
            },
        ],
    ),
    ItemSeed(
        key="building_issue",
        stage=StageEnum.PRE,
        title="건축물대장 발급하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        parent_key="illegal_building",
        what_is_it=(
            "건물의 구조, 용도, 면적, 위반 여부 등이 기록된 '건물 신분증' 같은 서류예요. "
            "정부24 홈페이지나 주민센터에서 무료로 발급받을 수 있어요."
        ),
        # 건축물대장을 발급받는 거예요. 정부24 홈페이지나 주민센터에서 무료로 발급받을 수 있어요.
        why_do_it=(
            "등기부등본에는 나오지 않는 건물의 법적 정보가 건축물대장에 담겨 있어요. "
            "불법 건물인지, 주거용으로 허가된 건물인지 파악하려면 반드시 필요해요."
        ),
        # 건축물대장은 '건물 신분증'같은 서류예요. 등기부등본에는 나오지 않는 건물의 법적 정보가
        # 건축물대장에 담겨 있어요. 불법 건물인지, 주거용으로 허가된 건물인지 파악하려면 반드시 필요해요.
        buttons=[
            {
                "label": "정부24 건축물대장 발급",
                "url": "https://www.gov.kr/mw/AA020InfoCappView.do?CappBizCD=15000000098&HighCtgCD=A02004002&tp_seq=01&Mcode=10205",
                "type": "secondary",
            },
            {
                "label": "건축물대장 발급하기",
                "type": "primary",
                "action_id": "building",
            },
        ],
    ),
    ItemSeed(
        key="building_analyze",
        stage=StageEnum.PRE,
        title="건축물대장 분석하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        parent_key="illegal_building",
        what_is_it=(
            "발급받은 건축물대장에서 이 집이 주거용으로 허가된 건물인지, 내가 계약하려는 "
            "방 번호가 대장상 호수와 일치하는지, 위반 건축물 표시가 없는지 확인하는 거예요."
        ),
        why_do_it=(
            "상가(근린생활시설)를 주거용으로 꾸민 집에 전세를 들면 주택임대차보호법 보호를 받지 "
            "못할 수 있어요. 또 대장상 호수가 다르면 전입신고 자체가 거부될 수 있어요."
        ),
        buttons=[
            {
                "label": "건축물대장 분석하러가기",
                "type": "primary",
                "action_id": "building",
            },
        ],
    ),
    # ═══════════════════════════════════════════════════════════════════════
    # 계약 중
    # ═══════════════════════════════════════════════════════════════════════
    ItemSeed(
        key="registry_recheck",
        stage=StageEnum.CONTRACT,
        title="등기부등본 한 번 더 확인하기 (계약 직전)",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        what_is_it=(
            "계약서에 도장을 찍기 직전, 등기부등본을 새로 발급해서 변화가 없는지 다시 확인하는 "
            "단계예요. '계약 전에 이미 봤는데 왜 또 봐요?'라고 생각할 수 있지만, 그 사이에 "
            "상황이 바뀔 수 있어요."
        ),
        why_do_it=(
            "같은 집에 여러 명과 이중계약을 맺거나, 갑자기 대출이 새로 설정되거나, 집이 다른 "
            "사람에게 팔리는 일이 실제로 발생해요. 계약서에 서명하기 직전 반드시 한 번 더 확인하세요."
        ),
        buttons=[
            {
                "label": "등기부등본 발급하러가기",
                "url": "https://www.iros.go.kr/index.jsp",
                "type": "secondary",
            },
            {
                "label": "등기부등본 분석하러가기",
                "type": "primary",
                "action_id": "registry",
            },
        ],
    ),
    ItemSeed(
        key="brokerage_fee",
        stage=StageEnum.CONTRACT,
        title="중개 수수료 확인하기",
        priority=PriorityEnum.OPTIONAL,
        is_mvp=False,
        what_is_it=(
            "공인중개사에게 내야 하는 중개 수수료는 법으로 한도가 정해져 있어요. 보증금과 지역에 "
            "따라 한도가 달라지며, 그 한도 내에서 협상이 가능해요. 부가가치세(VAT)는 별도 청구될 수 있어요."
        ),
        # 공인중개사에게 내야 하는 중개 수수료는 법으로 한도가 정해져 있기 때문에 확인하는 거예요.
        # 보증금과 지역에 따라 한도가 달라지며, 그 한도 내에서 협상이 가능해요. 부가가치세(VAT)는
        # 별도 청구될 수 있어요.
        why_do_it=(
            "한도를 모르면 과도한 수수료를 낼 수 있어요. 거래 전 반드시 법정 한도를 확인하고, "
            "만약 중개사의 고의/과실로 계약이 파기된다면 수수료를 내지 않아도 됩니다."
        ),
        buttons=[
            {
                "label": "한국공인중개사협회 중개보수 요율표",
                "url": "https://www.kar.or.kr/pinfo/brokerfee.asp",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="broker_verify",
        stage=StageEnum.CONTRACT,
        title="공인중개사 자격 확인하기",
        priority=PriorityEnum.OPTIONAL,
        is_mvp=False,
        what_is_it=(
            "집을 소개해 준 중개사가 국가에 등록된 정식 공인중개사인지, 영업 중인 정상 사무소인지 "
            "확인하는 단계예요. 국가공간정보포털에서 중개사 이름과 등록번호를 조회할 수 있어요."
        ),
        why_do_it=(
            "무등록 중개업자는 사고가 나도 책임을 지지 않고 보증보험도 없어서 어떤 보호도 받을 수 "
            "없어요. 중개사 확인은 거래 안전장치를 확보하는 가장 기본적인 방법이에요."
        ),
        buttons=[
            {
                "label": "공인중개사 자격 확인",
                "url": "https://www.vworld.kr/dtld/broker/dtld_list_s001.do",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="landlord_verify",
        stage=StageEnum.CONTRACT,
        title="집주인 신분증 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        is_group=True,
        what_is_it=(
            "지금 나와 계약하는 사람이 등기부등본에 적힌 실제 집주인이 맞는지, 신분증을 보고 "
            "직접 대조하는 과정이에요."
        ),
        why_do_it=(
            "가짜 집주인에게 속아 전세금을 통째로 잃는 게 가장 전형적인 전세사기 수법이에요. "
            "등기부등본 소유자 이름과 신분증을 반드시 대조하세요."
        ),
    ),
    ItemSeed(
        key="proxy_authorization",
        stage=StageEnum.CONTRACT,
        title="대리인과 계약할 때: 위임장 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        parent_key="landlord_verify",
        what_is_it=(
            "집주인이 직접 나오지 않고 대리인이 대신 나왔을 때, 집주인이 작성한 위임장을 확인하는 단계예요. "
            "위임장에는 인감도장이 명확히 찍혀 있어야 하며, 서명이나 지장으로 대체되거나 내용이 비어 있는 "
            "백지 위임장은 절대 수용해서는 안 됩니다."
        ),
        why_do_it=(
            "내가 철저히 서류 원본을 검증했다면, 대리인이 사기를 쳤더라도 법이 나를 보호해 주는 방어막(표현대리)이 "
            "생깁니다. 하지만 가족이라도 공식 위임장 확인을 소홀히 하면 보증금을 전부 잃을 수 있어요."
        ),
    ),
    ItemSeed(
        key="proxy_seal_verify",
        stage=StageEnum.CONTRACT,
        title="대리인과 계약할 때: 인감증명서 진위 및 송금 원칙 확인",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        parent_key="landlord_verify",
        what_is_it=(
            "위임장에 찍힌 도장과 '최근 3개월 이내 발급된 인감증명서 원본'의 도장이 완벽히 일치하는지 "
            "육안으로 대조하고, 정부24 시스템으로 증명서 진위를 검증하는 단계예요."
        ),
        why_do_it=(
            "인감증명서 원본 확인 없이 사본만 믿거나, 대리인 개인 계좌로 돈을 보내면 사기의 표적이 됩니다. "
            "대리인이 누구든 계약금과 잔금은 반드시 등기부등본상 소유주 본인의 명의로 된 계좌로만 송금하세요."
        ),
        buttons=[
            {
                "label": "인감증명 발급 사실 확인",
                "url": "https://www.gov.kr/mw/EgovPageLink.do?link=ingam/ingam",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="unpaid_tax",
        stage=StageEnum.CONTRACT,
        title="집주인의 미납 세금·임금채권 확인하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        what_is_it=(
            "집주인이 나라에 밀린 세금(조세채권)이나 본인 회사 직원에게 밀린 월급(임금채권)이 있는지 "
            "확인하는 단계예요. 임대인의 동의를 얻어 관할 세무서에서 미납 국세 등을 열람할 수 있어요."
        ),
        why_do_it=(
            "국가 세금과 직원의 최종 3개월치 임금 등은 경매 시 내 확정일자보다 무조건 먼저 배당되는 "
            "'0순위 채권'이에요. 등기부가 깨끗해도 세금이 체납되어 있으면 내 보증금이 밀릴 수 있으니 열람을 꼭 요구하세요."
        ),
        additional_note=(
            "임대인과 함께 관할 세무서를 방문하거나 임대인에게 동의서를 받아 단독 방문하여 확인할 수 있어요. "
            "공인중개사에게 시스템을 통한 체납 정보 확인을 당당하게 요구하세요."
        ),
    ),
    ItemSeed(
        key="resident_check",
        stage=StageEnum.CONTRACT,
        title="선순위 세입자 확인하기 (주민센터 방문)",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        applies_to=[PropertyTypeEnum.DETACHED, PropertyTypeEnum.MULTI_FAMILY],
        what_is_it=(
            "단독·다가구 주택의 경우, 나보다 먼저 이 집에 전입신고를 한 세입자가 있는지 주민센터에 방문하여 "
            "오프라인으로 발급되는 '전입세대확인서'와 '임대차 정보 제공 요청서'를 확인하는 절차예요."
        ),
        why_do_it=(
            "먼저 들어온 세입자는 경매 시 나보다 먼저 보증금을 챙겨서 나갈 권리(선순위 보증금)가 있어요. "
            "계약 전 공인중개사가 설명한 내용과 주민센터 발급 서류에 오차가 있다면 즉시 계약을 무효로 해야 합니다."
        ),
    ),
    ItemSeed(
        key="contract_draft",
        stage=StageEnum.CONTRACT,
        title="계약서 초안 미리 받아 검토하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        is_group=True,
        what_is_it=(
            "계약서에 서명하기 전에 초안을 미리 요청해서, 불리한 조항이나 이상한 내용이 있는지 "
            "검토할 시간을 갖는 거예요."
        ),
        why_do_it=(
            "계약서에 서명하면 그 내용에 법적으로 구속돼요. 서명 전에 꼼꼼히 검토하지 않으면 "
            "나중에 불리한 조항 때문에 피해를 볼 수 있어요."
        ),
    ),
    ItemSeed(
        key="contract_toxic",
        stage=StageEnum.CONTRACT,
        title="계약서 독소조항 확인 및 필수 방어 특약 넣기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=True,
        parent_key="contract_draft",
        what_is_it=(
            "임차인에게 일방적으로 불리한 독소조항을 찾아내고, 나를 보호해 줄 필수 특약을 추가하는 단계예요. "
            "특히 '잔금 지급일 다음 날까지는 집을 담보로 새로운 대출을 받지 않으며, 위반 시 계약을 즉시 해지하고 위약금을 지급한다'는 문구를 반드시 넣어야 해요."
        ),
        why_do_it=(
            "전입신고로 생기는 방어막(대항력)은 신고 다음날 0시(자정)부터 생기지만, 집주인의 담보대출은 당일 바로 효력이 생겨요. "
            "이 하루의 시간차를 노린 악의적 대출 사기를 막으려면 특약 설정이 생존의 마지노선입니다."
        ),
        buttons=[
            {
                "label": "계약서 분석하러가기",
                "type": "primary",
                "action_id": "contract",
            },
        ],
    ),
    ItemSeed(
        key="management_fee_check",
        stage=StageEnum.CONTRACT,
        title="관리비 세부 내역 산정 근거 요구하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        what_is_it=(
            "매월 내야 하는 관리비가 어떻게 산정되었는지 임대인에게 세부 부과 내역을 당당하게 요구하는 단계예요. "
            "2025년 법 개정으로 임차인은 이를 정당하게 요청할 수 있으며 임대인은 무조건 이에 따라야 해요."
        ),
        why_do_it=(
            "임대료 인상 상한선(5% 룰)을 피하기 위해 임대인이 관리비를 수십만 원씩 부풀리는 꼼수를 막기 위해서예요. "
            "실제 비용보다 부풀려진 부당한 관리비는 반환 청구 소송의 대상이 될 수 있는 강력한 무기가 됩니다."
        ),
    ),
    # ═══════════════════════════════════════════════════════════════════════
    # 계약 후
    # ═══════════════════════════════════════════════════════════════════════
    ItemSeed(
        key="balance_check",
        stage=StageEnum.POST,
        title="잔금 치르기 전 최종 점검하기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        what_is_it=(
            "전세 잔금을 내기 직전, 등기부등본을 새로 발급해서 변화가 없는지 확인하고, 이전 세입자가 "
            "제대로 퇴거했는지, 계약서 특약이 지켜졌는지 점검하는 단계예요."
        ),
        why_do_it=(
            "계약서 쓴 날부터 잔금 치르는 날 사이에 집주인이 대출을 새로 받거나, 다른 사람에게 집을 "
            "팔거나, 이중계약을 맺는 사례가 실제로 있어요. 잔금을 내는 순간 법적 보호가 시작되므로 "
            "그 직전에 반드시 확인해야 해요."
        ),
        buttons=[
            {
                "label": "등기부등본 발급하러가기",
                "url": "https://www.iros.go.kr/index.jsp",
                "type": "secondary",
            },
            {
                "label": "등기부등본 분석하러가기",
                "type": "primary",
                "action_id": "registry",
            },
        ],
    ),
    ItemSeed(
        key="move_in",
        stage=StageEnum.POST,
        title="전입신고하여 대항력 확보하기",
        priority=PriorityEnum.REQUIRED,
        is_mvp=True,
        what_is_it=(
            "①이 집에 실제로 이사해서 살고, ②주민센터에 '저 이사 왔어요'라고 신고(전입신고)하는 거예요. "
            "이 두 가지를 모두 마친 다음 날 0시(자정)부터 나를 지켜주는 '대항력'이 생겨요."
        ),
        why_do_it=(
            "대항력이 있으면 계약 기간 중에 집주인이 바뀌어도 새 집주인에게 '저 계약 기간 끝날 때까지 "
            "여기 살 거예요'라고 당당히 말할 수 있어요. 0시부터 효력이 발생하니 이사 당일 즉시 신고하세요."
        ),
        buttons=[
            {
                "label": "정부24 전입신고+",
                "url": "https://www.gov.kr/portal/onestopSvc/transferReport",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="photo",
        stage=StageEnum.POST,
        title="이사하기 전 집 상태 사진 찍어두기",
        priority=PriorityEnum.RECOMMENDED,
        is_mvp=False,
        what_is_it=(
            "입주 전 집 곳곳의 현재 상태(벽, 바닥, 창문 등)를 사진으로 꼼꼼히 찍어두는 거예요. "
            "퇴거할 때 원래부터 있던 하자인지, 내가 새로 만든 하자인지를 증명하는 증거가 돼요."
        ),
        # 입주 전 집 곳곳의 현재 상태(벽, 바닥, 창문 등)를 사진으로 꼼꼼히 찍어두는 거예요.
        why_do_it=(
            "사진이 없으면 나중에 퇴거할 때 원래 있던 흠집도 내 책임이 될 수 있어요. 집주인이 "
            "과도한 원상복구 비용을 요구할 때 반박하기 어려워지므로 꼭 찍어두세요."
        ),
        # 퇴거할 때 원래부터 있던 하자인지, 내가 새로 만든 하자인지를 증명하는 증거가 되기 때문에
        # 집주인이 과도한 원상복구 비용을 요구할 때 매우 큰 도움이 돼요.
    ),
    ItemSeed(
        key="lease_report",
        stage=StageEnum.POST,
        title="임대차 계약 신고하기",
        priority=PriorityEnum.REQUIRED,
        is_mvp=True,
        is_group=True,
        what_is_it=(
            "전세·월세 계약을 맺으면 그 내용을 정부에 공식으로 신고해야 하는 제도예요. "
            "이사 후 30일 안에 ① 내가 신고 대상인지 확인하고 → ② 대상이라면 신고를 완료하면 돼요."
        ),
        why_do_it=(
            "2025년 6월부터 과태료 유예기간이 완전히 종료됐어요. 기한을 넘기면 최대 30만 원, "
            "허위 신고 시 100만 원의 과태료가 부과되니 이사 직후 바로 확인하세요."
        ),
    ),
    ItemSeed(
        key="lease_report_eligible",
        stage=StageEnum.POST,
        title="임대차신고제 대상인지 확인하기",
        priority=PriorityEnum.REQUIRED,
        is_mvp=True,
        parent_key="lease_report",
        what_is_it=(
            "보증금 6,000만 원 초과 또는 월세 30만 원 초과인 계약이 신고 의무 대상이에요. "
            "두 조건 중 하나라도 해당하면 반드시 신고해야 하며, 아래 버튼으로 빠르게 확인할 수 있어요."
        ),
        # 보증금 6,000만 원 초과 또는 월세 30만 원 초과인 계약은 신고 의무 대상이기 때문에
        # 두 조건 중 하나라도 해당하면 반드시 신고해야 해요. 아래 버튼으로 빠르게 확인할 수 있어요.
        why_do_it=(
            "신고 대상인 줄 모르고 넘겼다가 과태료를 내는 사례가 많아요. "
            "또한 신고만 완료하면 확정일자가 자동으로 부여되어 주민센터 방문 없이 보증금 보호 순위를 확보할 수 있어요."
        ),
        buttons=[
            {
                "label": "임대차신고 대상 여부 확인",
                "url": "https://rtms.molit.go.kr/",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="lease_report_submit",
        stage=StageEnum.POST,
        title="임대차신고제 신고하기",
        priority=PriorityEnum.REQUIRED,
        is_mvp=True,
        parent_key="lease_report",
        what_is_it=(
            "임대인·임차인이 함께(또는 공인중개사를 통해) 계약 내용을 부동산거래관리시스템에 신고하는 단계예요. "
            "계약일로부터 30일 이내에 완료해야 하며, 신고 즉시 확정일자가 자동으로 부여돼요."
        ),
        why_do_it=(
            "확정일자가 생기면 집이 경매로 넘어가도 내 보증금을 돌려받을 우선순위(우선변제권)가 확보돼요. "
            "주민센터를 별도로 방문하지 않아도 신고 한 번으로 과태료 회피와 보증금 보호를 동시에 해결할 수 있어요."
        ),
        buttons=[
            {
                "label": "임대차신고제 신고하기",
                "url": "https://rtms.molit.go.kr/",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="fixed_date",
        stage=StageEnum.POST,
        title="확정일자 받기",
        priority=PriorityEnum.REQUIRED,
        is_mvp=True,
        parent_key="lease_report",
        what_is_it=(
            "계약서에 주민센터나 법원의 도장(확정일자)을 받는 거예요. 이 도장이 찍힌 날짜를 기준으로 "
            "집이 경매에 넘어가도 다른 사람보다 내 보증금을 우선해서 안전하게 돌려받을 강력한 권리(우선변제권)가 생겨요."
        ),
        why_do_it=(
            "전입신고만 하면 쫓겨나지 않을 힘(대항력)은 생기지만, 돈을 돌려받을 순위는 정해지지 않아요. "
            "확정일자까지 당일에 같이 받아야 완전한 보호막이 완성돼요. "
            "임대차신고제 대상이 아닌 소액 계약(보증금 6,000만 원 이하·월세 30만 원 이하)은 신고 시 확정일자가 자동 부여되지 않으니 반드시 따로 챙기세요."
        ),
        additional_note="주민센터에서 전입신고와 함께 확정일자 신청을 한 번에 처리하는 게 가장 안전해요.",
        buttons=[
            {
                "label": "온라인등기소 전자확정일자 신청",
                "url": "https://www.iros.go.kr/index.jsp#",
                "type": "secondary",
            },
        ],
    ),
    ItemSeed(
        key="deposit_insurance",
        stage=StageEnum.POST,
        title="전세보증금 반환보증 가입하기",
        priority=PriorityEnum.OPTIONAL,
        is_mvp=True,
        what_is_it=(
            "전세계약이 끝났을 때 집주인이 보증금을 돌려주지 않으면, HUG(주택도시보증공사)나 "
            "SGI서울보증이 집주인 대신 내 돈을 먼저 돌려주는 보험이에요."
        ),
        why_do_it=(
            "전세사기는 대부분 계약이 끝난 후 돈을 돌려받지 못하는 상황에서 폭발해요. "
            "최악의 상황을 대비한 마지막이자 가장 확실한 안전망이므로 가입 조건이 된다면 무조건 가입하세요."
        ),
        buttons=[
            {
                "label": "HUG 전세보증금반환보증",
                "url": "https://www.khug.or.kr/hug/web/ig/dr/igdr000001.jsp",
                "type": "secondary",
            },
            {
                "label": "SGI 전세금보장신용보험",
                "url": "https://www.sgic.co.kr/biz/ccp/index.html?p=CCPPRD040301F01",
                "type": "secondary",
            },
            {
                "label": "HF 전세보증금반환보험",
                "url": "https://www.hf.go.kr/ko/sub02/sub02_05_06.do",
                "type": "secondary",
            },
        ],
    ),
]


# ---------------------------------------------------------------------------
# 시드 실행
# ---------------------------------------------------------------------------


async def main() -> None:
    async with async_session_factory() as session:
        # 1. PropertyType upsert
        type_id_by_code: dict[PropertyTypeEnum, int] = {}

        for code, name in PROPERTY_TYPE_SEEDS:
            result = await session.execute(
                select(PropertyType).where(PropertyType.code == code)
            )
            pt = result.scalar_one_or_none()
            if pt is None:
                pt = PropertyType(code=code, name=name)
                session.add(pt)
                await session.flush()
                print(f"  생성: {name}")
            else:
                print(f"  건너뜀: {name}")
            type_id_by_code[code] = pt.id

        # 2. ChecklistItem 삽입 (title + stage 기준 중복 방지)
        item_id_by_key: dict[str, int] = {}

        for seed in ITEM_SEEDS:
            result = await session.execute(
                select(ChecklistItem).where(
                    ChecklistItem.title == seed.title,
                    ChecklistItem.stage == seed.stage,
                )
            )
            item = result.scalar_one_or_none()

            if item is None:
                item = ChecklistItem(
                    stage=seed.stage,
                    title=seed.title,
                    priority=seed.priority,
                    content=seed.content,
                )
                session.add(item)
                await session.flush()
                print(f"  [ChecklistItem] 생성: [{seed.stage.value}] {seed.title[:40]}")
            else:
                print(
                    f"  [ChecklistItem] 건너뜀: [{seed.stage.value}] {seed.title[:40]}"
                )

            item_id_by_key[seed.key] = item.id

        # 3. TypeItemMapping 삽입
        #    applies_to=None → 전체 주택 유형에 매핑
        mapping_pairs: list[tuple[int, int]] = []

        for seed in ITEM_SEEDS:
            targets = (
                seed.applies_to
                if seed.applies_to is not None
                else list(PropertyTypeEnum)
            )
            item_id = item_id_by_key[seed.key]
            for code in targets:
                mapping_pairs.append((type_id_by_code[code], item_id))

        # 이미 존재하는 매핑 조회
        existing_result = await session.execute(
            select(TypeItemMapping.type_id, TypeItemMapping.item_id).where(
                tuple_(TypeItemMapping.type_id, TypeItemMapping.item_id).in_(
                    mapping_pairs
                )
            )
        )
        existing_pairs: set[tuple[int, int]] = {
            (r.type_id, r.item_id) for r in existing_result
        }

        new_count = 0
        for type_id, item_id in mapping_pairs:
            if (type_id, item_id) not in existing_pairs:
                session.add(TypeItemMapping(type_id=type_id, item_id=item_id))
                new_count += 1

        await session.commit()

        print("\n시드 완료")
        print(f"  ChecklistItem 총 항목 수 : {len(ITEM_SEEDS)}개")
        print(f"  TypeItemMapping 신규 생성: {new_count}건")
        print(f"  TypeItemMapping 총 매핑 수: {len(mapping_pairs)}건")


if __name__ == "__main__":
    asyncio.run(main())
