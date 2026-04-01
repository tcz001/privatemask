import re
from typing import Iterable, List

from .entities import Entity


PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
PHONE_WITH_SEP_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{2}[- ]?\d{4}[- ]?\d{4}(?!\d)")
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9._%+-])")
ID_CARD_RE = re.compile(r"(?<!\d)(?:\d{17}[\dXx]|\d{15})(?!\d)")
ADDRESS_PATTERNS = (
    re.compile(
        r"(?:地址|住址|收货地址)[:：]?"
        r"[^\n，。,；;]{4,40}"
        r"(?:省|市|自治区|自治州|区|县|乡|镇|街道|路|街|道|巷|村|社区|小区|大厦|园区|栋|幢|单元|室|号)"
        r"[^\n，。,；;]{0,20}"
    ),
    re.compile(
        r"[\u4e00-\u9fffA-Za-z0-9\-]{2,}"
        r"(?:省|市|自治区|自治州)"
        r"[\u4e00-\u9fffA-Za-z0-9\-]{0,24}"
        r"(?:区|县|乡|镇|街道|路|街|道|巷|村|社区|小区|大厦|园区|栋|幢|单元|室|号)"
        r"[\u4e00-\u9fffA-Za-z0-9\-号室栋幢单元楼层]{0,20}"
    ),
    re.compile(
        r"[\u4e00-\u9fffA-Za-z0-9\-]{2,}"
        r"(?:路|街|道|巷)"
        r"[\u4e00-\u9fffA-Za-z0-9\-]{1,20}"
        r"(?:号|弄|室|栋|幢|单元)"
        r"[\u4e00-\u9fffA-Za-z0-9\-]{0,10}"
    ),
)

CHINESE_SURNAMES = {
    "赵", "钱", "孙", "李", "周", "吴", "郑", "王", "冯", "陈", "褚", "卫", "蒋", "沈", "韩", "杨",
    "朱", "秦", "尤", "许", "何", "吕", "施", "张", "孔", "曹", "严", "华", "金", "魏", "陶", "姜",
    "戚", "谢", "邹", "喻", "柏", "水", "窦", "章", "云", "苏", "潘", "葛", "奚", "范", "彭", "郎",
    "鲁", "韦", "昌", "马", "苗", "凤", "花", "方", "俞", "任", "袁", "柳", "鲍", "史", "唐", "费",
    "廉", "岑", "薛", "雷", "贺", "倪", "汤", "滕", "殷", "罗", "毕", "郝", "邬", "安", "常", "乐",
    "于", "时", "傅", "皮", "卞", "齐", "康", "伍", "余", "元", "卜", "顾", "孟", "平", "黄", "和",
    "穆", "萧", "尹", "姚", "邵", "湛", "汪", "祁", "毛", "禹", "狄", "米", "贝", "明", "臧", "计",
    "伏", "成", "戴", "谈", "宋", "茅", "庞", "熊", "纪", "舒", "屈", "项", "祝", "董", "梁", "杜",
    "阮", "蓝", "闵", "席", "季", "麻", "强", "贾", "路", "娄", "危", "江", "童", "颜", "郭", "梅",
    "盛", "林", "刁", "钟", "徐", "邱", "骆", "高", "夏", "蔡", "田", "樊", "胡", "凌", "霍", "虞",
    "万", "支", "柯", "昝", "管", "卢", "莫", "经", "房", "裘", "缪", "干", "解", "应", "宗", "丁",
    "宣", "贲", "邓", "郁", "单", "杭", "洪", "包", "诸", "左", "石", "崔", "吉", "钮", "龚", "程",
    "嵇", "邢", "滑", "裴", "陆", "荣", "翁", "荀", "羊", "於", "惠", "甄", "麴", "家", "封", "芮",
    "羿", "储", "靳", "汲", "邴", "糜", "松", "井", "段", "富", "巫", "乌", "焦", "巴", "弓", "牧",
    "隗", "山", "谷", "车", "侯", "宓", "蓬", "全", "郗", "班", "仰", "秋", "仲", "伊", "宫", "宁",
    "仇", "栾", "暴", "甘", "钭", "厉", "戎", "祖", "武", "符", "刘", "景", "詹", "束", "龙", "叶",
    "幸", "司", "韶", "郜", "黎", "蓟", "薄", "印", "宿", "白", "怀", "蒲", "邰", "从", "鄂", "索",
    "咸", "籍", "赖", "卓", "蔺", "屠", "蒙", "池", "乔", "阴", "郁", "胥", "能", "苍", "双", "闻",
    "莘", "党", "翟", "谭", "贡", "劳", "逄", "姬", "申", "扶", "堵", "冉", "宰", "郦", "雍", "却",
    "璩", "桑", "桂", "濮", "牛", "寿", "通", "边", "扈", "燕", "冀", "郏", "浦", "尚", "农", "温",
    "别", "庄", "晏", "柴", "瞿", "阎", "充", "慕", "连", "茹", "习", "宦", "艾", "鱼", "容", "向",
    "古", "易", "慎", "戈", "廖", "庾", "终", "暨", "居", "衡", "步", "都", "耿", "满", "弘", "匡",
    "国", "文", "寇", "广", "禄", "阙", "东", "欧", "殳", "沃", "利", "蔚", "越", "夔", "隆", "师",
    "巩", "厍", "聂", "晁", "勾", "敖", "融", "冷", "訾", "辛", "阚", "那", "简", "饶", "空", "曾",
}

NAME_CONTEXT = ("姓名", "联系人", "用户", "客户", "先生", "女士", "同学", "老师", "收件人", "我是", "叫")
NAME_RE = re.compile(r"[\u4e00-\u9fff]{2,4}")
NAME_CONTEXT_PATTERNS = (
    re.compile(r"(?:姓名|联系人|收件人|用户|客户)[:：]?([\u4e00-\u9fff]{2,4})"),
    re.compile(r"(?:我是|我叫)([\u4e00-\u9fff]{2,4})"),
)


def detect_phones(text: str) -> List[Entity]:
    entities = []
    seen = set()
    for pattern in (PHONE_WITH_SEP_RE, PHONE_RE):
        for match in pattern.finditer(text):
            value = match.group(0)
            normalized = re.sub(r"[\s-]", "", value)
            if normalized in seen:
                continue
            seen.add(normalized)
            entities.append(
                Entity(
                    entity_type="phone",
                    start=match.start(),
                    end=match.end(),
                    value=value,
                    detector="regex-phone",
                    confidence=0.99,
                )
            )
    return entities


def detect_names(text: str) -> List[Entity]:
    entities: List[Entity] = []
    for pattern in NAME_CONTEXT_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(1)
            if value[0] not in CHINESE_SURNAMES:
                continue
            entities.append(
                Entity(
                    entity_type="name",
                    start=match.start(1),
                    end=match.end(1),
                    value=value,
                    detector="context-name",
                    confidence=0.96,
                )
            )
    for match in NAME_RE.finditer(text):
        value = match.group(0)
        if value[0] not in CHINESE_SURNAMES:
            continue
        if value.endswith(("小区", "大道", "路", "街", "公司", "社区")):
            continue
        context_window = text[max(0, match.start() - 4): min(len(text), match.end() + 4)]
        if any(token in context_window for token in NAME_CONTEXT):
            confidence = 0.93
        elif len(value) == 2:
            confidence = 0.72
        else:
            confidence = 0.82
        entities.append(
            Entity(
                entity_type="name",
                start=match.start(),
                end=match.end(),
                value=value,
                detector="heuristic-name",
                confidence=confidence,
            )
        )
    return _dedupe_entities(entities)


def detect_emails(text: str) -> List[Entity]:
    entities = []
    for match in EMAIL_RE.finditer(text):
        entities.append(
            Entity(
                entity_type="email",
                start=match.start(),
                end=match.end(),
                value=match.group(0),
                detector="regex-email",
                confidence=0.99,
            )
        )
    return entities


def detect_id_cards(text: str) -> List[Entity]:
    entities = []
    for match in ID_CARD_RE.finditer(text):
        value = match.group(0)
        entities.append(
            Entity(
                entity_type="id_card",
                start=match.start(),
                end=match.end(),
                value=value,
                detector="regex-id-card",
                confidence=0.99,
            )
        )
    return entities


def detect_addresses(text: str) -> List[Entity]:
    entities = []
    for pattern in ADDRESS_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(0)
            if len(value) < 6:
                continue
            if any(token in value for token in ("手机号", "电话", "姓名", "联系人")):
                continue
            entities.append(
                Entity(
                    entity_type="address",
                    start=match.start(),
                    end=match.end(),
                    value=value,
                    detector="heuristic-address",
                    confidence=0.88,
                )
            )
    return _dedupe_entities(entities)


def detect_all(text: str) -> List[Entity]:
    entities = (
        detect_phones(text)
        + detect_emails(text)
        + detect_id_cards(text)
        + detect_addresses(text)
        + detect_names(text)
    )
    return sorted(_dedupe_entities(entities), key=lambda item: (item.start, -(item.end - item.start)))


def _dedupe_entities(entities: Iterable[Entity]) -> List[Entity]:
    deduped: List[Entity] = []
    for entity in sorted(entities, key=lambda item: (item.start, -(item.end - item.start), item.entity_type)):
        overlap = next(
            (
                existing
                for existing in deduped
                if not (entity.end <= existing.start or entity.start >= existing.end)
            ),
            None,
        )
        if overlap is None:
            deduped.append(entity)
            continue
        if entity.confidence > overlap.confidence or (
            entity.confidence == overlap.confidence and (entity.end - entity.start) > (overlap.end - overlap.start)
        ):
            deduped.remove(overlap)
            deduped.append(entity)
    return sorted(deduped, key=lambda item: (item.start, item.end))
