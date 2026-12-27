"""Narrow distinctions between quoted UI, discussion, and committee requests."""
import re


_PROMPT = re.compile(
    r"(?:\b(?:screen|dialog|prompt|button|interface|modal|pairing link|app|browser|menu|UI)\b"
    r"[^.?!\n]{0,56}\b(?:says?|shows?|asks?|reads?|displays?|prompts?)\b[^.?!\n]{0,34}"
    r"|(?:弹窗|按钮|对话框|配对链接|界面|屏幕).{0,20}?(?:显示|提示|询问|弹出))"
    r"""[\s:：]*["“‘「『]([^"”’」』\n]{1,108}[?？])["”’」』]""", re.I)
_SELF_ANSWER = re.compile(
    r"\bwho\s+(?!should\b|can\b|will\b|could\b|would\b)[^?!.;\n]{3,105}\?"
    r"(?=[ \t]+(?:those|people|users|developers|participants)\s+(?:who|that)\s+\w+)"
    r"|谁[^？?。！\n]{2,62}[?？](?=\s*(?:是|就是|正是)?那些.{2,40}的(?:人|用户|开发者))", re.I)
_DIRECT = re.compile(r"\b(?:you|your|committee|please|grant|deadline|funding)\b|委员会|请问|你们|贵方|拨款", re.I)
_FIXED = re.compile(r"已(?:经)?(?:修复|解决|修正|改好)|\b(?:fixed|resolved|patched)\b", re.I)
_CHECK = re.compile(r"(?:请|烦请|麻烦)(?:大家|委员(?:会)?|你们|您)?(?:帮忙)?(?:再(?:次)?)?(?:检查|复查|复测|重测|测一?下|验证)"
                    r"|\b(?:please|kindly|could you|can you)\s+(?:re-?test|check again|verify the fix|try again)\b", re.I)
_FUTURE = re.compile(r"未修复|尚未|还没|暂不|无需|不必|不用|之后再|下周再|修复后|如果|计划修复"
                     r"|\b(?:not|once|if|when|after|will be|isn't|hasn't|isn’t|hasn’t)\b", re.I)
_SCHEDULE = re.compile(r"(?:每周|周报|每星期|定期更新)|\b(?:weekly (?:reports?|updates?)|updates? every|every (?:mon|tue|wed|thu|fri|sat|sun))", re.I)
_ACCEPT = re.compile(r"^(?:完全没问题|这个时间可以|按这个时间更新|时间安排没问题|时间可以|这个时间没问题)"
                     r"(?:[，,。！!\s]|$)|^(?:that (?:time |schedule )?works for (?:us|me)|that time is fine)\b", re.I)
_PROMOTION = re.compile(r"推广|宣传|转发|征集.{0,12}反馈|\b(?:promote|publicize|share (?:our|my|this) post)\b", re.I)
_CONDITIONAL = re.compile(r"(?:可以|考虑).{0,12}(?:转发|推广|宣传)|\b(?:may|could|can)\s+(?:consider\s+)?(?:help(?:ing)? (?:to )?)?(?:forward|promote|share)\b", re.I)


def prose(text):
    """Ignore only local UI punctuation and explicit in-paragraph self-answers."""
    def prompt(match):
        if _DIRECT.search(match[1]):
            return match[0]
        return match[0].replace(match[1], match[1][:-1])
    text = re.sub(r"(?<=\[\])\?(?=\s*\|)", "", text)
    text = _PROMPT.sub(prompt, text)
    return _SELF_ANSWER.sub(lambda m: m[0] if _DIRECT.search(m[0]) else m[0][:-1], text)


def retest(text):
    for part in re.split(r"[\n。！!;；]|(?<=\.)\s+", re.sub(r"https?://\S+", "", text)):
        if _FIXED.search(part) and _CHECK.search(part) and not _FUTURE.search(part):
            return True
    return bool(re.search(r"(?:已(?:经)?(?:修复|解决|修正)|\b(?:fixed|resolved|patched)\b)[。.!！]\s*"
                          r"(?:请(?:再次)?(?:复测|检查|重测)|please (?:re-?test|check again|try again))", text, re.I)
                and not _FUTURE.search(text))


def subject(text):
    if _SCHEDULE.search(text) and len(re.findall(r"[?？]+", text)) == 1 and re.search(
            r"does (?:that|this) (?:time )?work for you|is (?:that|this) (?:time|schedule) (?:ok|fine)"
            r"|这个时间(?:可以|合适)吗|这样安排可以吗", text, re.I):
        return "schedule"
    if _PROMOTION.search(text) and len(re.findall(r"[?？]+", text)) == 1:
        return "promotion"
    return ""


def answer(text):
    text = re.sub(r"^(?:(?:hi|hello)\s+)?@[\w.-]+[,，]?\s*", "", text.strip(), flags=re.I)
    if _ACCEPT.search(text) and not re.search(r"但是|不过|还需|暂时|待确认|稍后|[?？]|\b(?:but|unless|pending)\b", text, re.I):
        return "schedule"
    if _CONDITIONAL.search(text) and re.search(r"\b(?:if you|otherwise|please specify)\b|如果|请先", text, re.I):
        return "promotion"
    return ""
