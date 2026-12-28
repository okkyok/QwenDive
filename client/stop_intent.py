"""Recognize direct requests to interrupt the desktop assistant, not quoted words.

Use partial=True for unfinished ASR. A fragment such as "取消" can grow into
"取消订阅", so defer it until the final transcript. Explicit imperatives can
interrupt early. This is a small trilingual grammar, not a speaker detector.
Japanese puts the verb last and quotes afterwards ("止めてと入力して"), so a bare
te-form is deferred too. Only a hurried or polite request interrupts early.
Only the leading command is examined. ASR that drops a dictation prefix or
rewrites an earlier hypothesis can still change the apparent intent.
"""
from __future__ import annotations

import re
import unicodedata

_SEPARATOR = re.compile(r"[,。.!?;:、…]+")
_PREFIX = re.compile(
    r"^(?:(?:hey\s+)?(?:qwen\s*dive|sky\s*dive|千跃|问跃|天问|小云|(?:电脑|ai|小)?助手)"
    r"|请你?|麻烦你?|你好|你|给我|帮我|哎呀?|喂|不对|错了|太[笨傻]了"
    r"|please\b|(?:can|could|would) you\b)[\s,。.!?;:、…]*"
)
_PREFIX_JA = re.compile(
    r"^(?:ねえ|ねぇ|おい|あのう?|え[えー]?っ?と|あっ?(?=[\s,。!、])|いや|違う|違います|ちがう|すみません|お願い(?=[\s,。!、])"
    r"|アシスタント)[\s,。.!?;:、…]*"
)
_URGENT_JA = re.compile(r"^(?:今すぐに?|すぐに?|早く|はやく|ちょっと|一旦|いったん|とりあえず|全部|もう(?!いい|結構))")
_URGENT = re.compile(r"^(?:现在就?|先|立刻|马上|立即|赶紧|赶快|快点?|暂时|紧急|千万|全部|全都|都)")
_OBJECT = (
    r"(?:(?:现在|当前|这[个次]|那[个次]|所有|全部|刚[才刚]|手头|眼下|正(?:在)?(?:做|处理|执行|进行|运行))的?){0,2}"
    r"(?:操作|任务|命令|指令|动作|步骤|请求)"
)
_ACTION = (
    r"(?:操作|动手|动|按|点(?:击|开)?|输入|打字|修改|执行|运行|做|弄|滑动|滚动|拖动|控制|移动|发送|提交|打开|说话|说)"
    rf"(?:鼠标|键盘|屏幕|电脑|这[个里]|那[个里]|它|下去|{_OBJECT})?"
)
_ZH = re.compile(
    r"(?:"
    r"停(?:一停|下(?:来)?|住|手|一会儿?)?|暂停|停止|取消掉?|中止|终止|急停|打住|到此为止"
    rf"|(?:把|将){_OBJECT}(?:先|立刻|马上)?(?:停下(?:来)?|暂停|停止|终止|中止|取消掉?)"
    r"|算了|我操|等(?:一下|一等|一会儿?|会儿?|等)"
    rf"|(?:停止|暂停|取消|中止|终止)(?:{_OBJECT}|{_ACTION})"
    r"|(?:不要|不用|别|不许|不准|不必|禁止)(?:再|给我|先|继续){0,3}"
    rf"(?:继续(?:下去|{_OBJECT})?|{_ACTION})"
    r")(?:了|啦|吧|啊|呀|哈|哦|好吗|好不好|一下|谢谢){0,3}"
)
_WORK_JA = r"(?:(?:今|現在|実行中|その|この|全部|すべて|全て)の?)?(?:操作|作業|処理|動作|タスク|実行|入力|クリック|それ|これ)"
_POLITE_JA = r"(?:ください|下さい|くれ(?:る|ますか|ませんか)?|もらえ(?:る|ますか|ませんか)|ちょうだい|お願い(?:します)?)"
_JA = re.compile(
    r"(?:"
    rf"(?:{_WORK_JA}[をは]?)?(?:"
    r"(?:[止停]め|とめ|やめ|辞め|取りやめ|取り消し|待っ|まっ|[止停]まっ|とまっ"
    rf"|(?:一時停止|停止|中止|中断|キャンセル|取り消し|ストップ)(?:を)?し)て{_POLITE_JA}?"
    r"|[止停]めろ|とめろ|やめろ|やめ|待て|待った|[止停]まれ|とまれ"
    r"|(?:一時停止|停止|中止|中断|キャンセル|取り消し|ストップ)(?:しろ|する)?)"
    r"|お待ちください|もういい(?:です)?|もう結構(?:です)?"
    r"|(?:(?:マウス|画面|キーボード|それ|これ|何)[をにも]?)?(?:続け|動かさ|動か|触ら|押さ|さわら|し"
    rf"|(?:クリック|入力|操作|実行|送信)し)ないで{_POLITE_JA}?"
    r"|(?:(?:マウス|画面|キーボード|それ|これ|何)[をにも]?)?(?:続ける|動かす|動く|触る|押す|さわる|する"
    r"|(?:クリック|入力|操作|実行|送信)する)な"
    r")(?:よ|ね|って|ってば|っ|ー){0,2}"
)
_JA_QUOTED = re.compile(r"^[」』\"']?(?:と|って)(?:いう|言う|書|打|入力|検索|話|言|表示|返信|送)")
_EN = re.compile(
    r"(?:(?:stop|pause|wait|halt|abort|cancel)"
    r"(?: (?:it|that|this|here|everything|all|(?:the |this |all |current )?(?:operation|task|command)s?"
    r"|typing|clicking|moving|scrolling|doing that|what you(?:'re| are) doing))?"
    r"|wait (?:a |one )?(?:sec(?:ond)?|minute|moment)|hold on|hang on|never ?mind"
    r"|(?:don't|do not) (?:continue|proceed|click|type|move|keep (?:clicking|typing)"
    r"|(?:click|touch|do|execute) (?:it|that|anything)))"
    r"(?: (?:now|right now|immediately|please|anymore)){0,2}"
)
_DEFER = {"停", "暂停", "停止", "取消", "中止", "终止", "我操", "算了", "等会", "等会儿",
          "stop", "pause", "wait", "cancel", "halt", "abort"}
_MENTION = re.compile(r"^(?:这个(?:词|字|按钮)|是什么|什么意思|怎么|为什么|如何|在哪|what does|what is|how do)")


def is_stop_intent(text: str, *, partial: bool = False) -> bool:
    """True for an imperative stop. Never scan arbitrary substrings for stop words."""
    if not isinstance(text, str):
        return False
    s = unicodedata.normalize("NFKC", text).casefold().replace("’", "'").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"(?<=[\u3040-\u30ff\u3400-\u9fff]) (?=[\u3040-\u30ff\u3400-\u9fff])", "", s)
    urgent = False
    for _ in range(8):
        prefix = _PREFIX.match(s) or _PREFIX_JA.match(s)
        if prefix:
            s = s[prefix.end():]
            continue
        adverb = (_URGENT.match(s) or _URGENT_JA.match(s))
        if not adverb:
            break
        urgent = True
        s = s[adverb.end():].lstrip(" ,、。!")
    parts = _SEPARATOR.split(s, maxsplit=1)
    clause = parts[0].strip()
    if not clause or (clause in _DEFER and len(parts) > 1 and _MENTION.match(parts[1].strip())):
        return False
    if re.fullmatch(r"停{2,}|stop(?: stop)+", clause):
        return True
    if partial and clause in _DEFER and not (urgent and clause == "停"):
        return False
    if _JA.fullmatch(clause):
        if len(parts) > 1 and _JA_QUOTED.match(parts[1].strip()):
            return False
        return not partial or urgent or bool(re.search(rf"[てで]{_POLITE_JA}$", clause))
    if re.fullmatch(r"((?:[止停]め|とめ|やめ|待っ)て|ストップ)\1+", clause):
        return True
    return bool(_ZH.fullmatch(clause) or _EN.fullmatch(clause))
