"""Identify the named activity and the official window shared by two reports."""
import re
import unicodedata


ACTIVITY_TYPES = ("activity", "reward", "web")
OFFICIAL = ("official", "official_rule")
NOTICE_PREFIX = re.compile(r"^(?:\s*(?:【(?:公告|活动|资讯)】|\[(?:公告|活动|资讯)\]))+")
# A quoted name may also introduce several different modes, shops or phases.
# Only drop text which describes opening the named web event itself.
WEB_LAUNCH = re.compile(
    r"^[「【]([^」】\n]{2,60})[」】][\s—–-]*(?:《[^》]+》)?网页活动"
    r"(?:正式|现已)?(?:开启|上线)[!！。]?(?:[，,]参与活动领取限时奖励[!！。]?)?$"
)


def activity_title(event):
    title = NOTICE_PREFIX.sub("", unicodedata.normalize("NFKC", event["title"])).strip()
    if event["eventType"] == "web":
        launch = WEB_LAUNCH.fullmatch(title)
        if launch:
            title = launch[1]
    return re.sub(r"[\s：:，,！!。·•丨|“”「」【】《》\[\]]", "", title).casefold()


def same_activity_window(a, b):
    """Called for the same normalized title, type, game and server across portals."""
    if a["eventType"] not in ACTIVITY_TYPES or any(
        e.get("reviewRequired") or e.get("conflict") or
        any(e.get(side + "TimeConfidence") not in OFFICIAL for side in ("start", "end"))
        for e in (a, b)
    ):
        return False
    for side in ("start", "end"):
        left = a.get(side + "Time") or a.get(side + "Date")
        right = b.get(side + "Time") or b.get(side + "Date")
        if left and right and left != right:
            return False

    if a.get("endVersion") or b.get("endVersion"):
        return (all(a.get(k) and a[k] == b.get(k) for k in ("startVersion", "endVersion", "startCondition", "endCondition"))
                and a.get("reward") == b.get("reward"))

    period = a.get("limitedToVersion")
    if period and period == b.get("limitedToVersion"):
        return (a.get("endCondition") == b.get("endCondition") == period + "版本结束前" and
                a.get("startCondition") == b.get("startCondition"))

    version = a.get("version")
    if not version or version != b.get("version"):
        return False
    # The game-client notice may omit the calendar date preceding the version-update condition.
    return (a.get("startCondition") == b.get("startCondition") == version + "版本更新后" and
            bool(a.get("endTime") or a.get("endDate")) and
            (a.get("endTime"), a.get("endDate")) == (b.get("endTime"), b.get("endDate")))
