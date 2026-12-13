"""Explicit version intervals, with no conversion to calendar dates."""
import re
import unicodedata


DELIMITER = r"(?:[~～—–−－-]+|至|到)"
LOGIN_REWARD = re.compile(r"登录(?:游戏)?[ \t]*(?:[，,][ \t]*)?(?:即可?|就(?:可|能)?|便可)[ \t]*(?:免费)?(?:领取?|获得|获取|得到?)")
VERSION_SPAN = re.compile(
    r"(?<![\d.．])(?P<span>(?:自|从)?(?P<first>\d{1,2}[.．]\d{1,2}(?:[.．]\d{1,2})?)\s*版本\s*"
    r"(?P<opening>(?:更新|开启|开服)(?:完成)?后)起?\s*" + DELIMITER +
    r"\s*(?P<last>\d{1,2}[.．](?:\d{1,2}(?:[.．]\d{1,2})?|[xX]))\s*版本\s*结束前)"
)
# An unlabelled span must directly govern the login action, not another paragraph or draw.
LOGIN_SPAN = re.compile(
    VERSION_SPAN.pattern + r"[ \t]*(?:[，,：:][ \t]*)?(?:\r?\n[ \t]*)?" + LOGIN_REWARD.pattern +
    r"(?P<gift>[^，,。！？!?；;\n]{1,180})(?=[，,。！!；;\n]|$)"
)


def release_number(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+(?:\.\d+)+", value):
        return None
    parts = [int(n) for n in value.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def version_fields(match, *, bounded):
    # Normalize numeric tokens only. Keep the original typography of the evidence and gift.
    first, last = (unicodedata.normalize("NFKC", match[key]) for key in ("first", "last"))
    fields = dict(startCondition=first + "版本" + match["opening"], endCondition=last + "版本结束前",
                  startTimePrecision="relative", endTimePrecision="relative",
                  startTimeConfidence="official", endTimeConfidence="official",
                  timeRange=match["span"], originalTimeText=match["span"])
    if first == last:
        fields["limitedToVersion"] = first
    if bounded and release_number(last):
        fields.update(version=first, startVersion=first, endVersion=last)
        if release_number(first) > release_number(last):
            fields["reviewRequired"] = True
    return fields
