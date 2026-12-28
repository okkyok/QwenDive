"""Split the request from its arguments before routing it or choosing a search scope."""
from __future__ import annotations

import re
from dataclasses import dataclass

# Trim at clause boundaries only. Never normalize spaces or punctuation in a query.
_PREFIX = re.compile(
    r"^(?:hey\b|qwen\s*dive|sky\s*dive|千跃|问跃|天问|小云|助手|请你?|麻烦你?|帮我|给我|"
    r"帮忙|请帮忙|劳驾|我想(?:请你)?|你能不能|能不能|能否|可不可以|可以帮我|"
    r"(?:等|等到)(?:你|助手)?(?:做|处理|执行|操作)完(?:了|之后|以后|后)?|"
    r"现在|先|再|然后|接着|接下来|顺便|继续|please\b|could you\b|can you\b)[\s，,。:：]*", re.I,
)
_HERE = re.compile(
    r"^(?:(?:只|仅|就|仅仅)?在(?:这(?:里|儿|边)|里(?:面|边)?|这(?:个|一)?|当前|刚(?:刚|才)打开的?)"
    r"(?:面|个)?(?:页面|网页|网站|窗口|应用|软件|平台|程序|界面|标签页|站点|页|app)?(?:里(?:面)?|内|中|上)?"
    r"|(?:只|仅|就)?在?(?:站内|本(?:页面?|窗口|站|应用))(?:中|内|上|里)?|within (?:this|the current) (?:page|site|app)\b)[，,\s]*", re.I,
)
_WEB = re.compile(r"^(?:全网|上网|去网上|到网上|在网上|网上|搜索引擎|用(?:浏览器|搜索引擎)|在浏览器(?:里|中)|web\s+search\b|search (?:the )?web\b)", re.I)
_SEARCH = re.compile(
    r"^(?:搜索|搜一搜|搜下|搜一下|搜个|搜(?!狗)|查找|查一下|查一查|检索|search(?:\s+for)?\s+|find\s+)"
    r"(?:一下)?[ \t:：]*(.+)$", re.I,
)
_LITERAL = re.compile(
    r"^(?:输入|键入|打字|打出|填写|写入|写下|写上|粘贴|复制|朗读|念出|读出|听写|"
    r"(?:在|往)[^，。；！？\n]{1,32}?(?:里|中|上)?(?:输入|写入|写上|写下|填入|键入)|"
    r"把.{1,80}(?:写入|输入|填入|记在|复制到)|(?:type|write|enter|paste|dictate)\b)", re.I,
)
_QUERY = re.compile(
    r"^(?:(?:你|我|你们|它|刚才|刚刚|刚|刚才的|之前|这次|上次|这一步|能解释一下|能告诉我|到底|请问)[，,\s]*){0,5}"
    r"(?:为什么|怎么会|怎么又|怎么才|怎么能|怎么做|怎么用|怎么操作|怎样|如何|为啥|是否|是不是|"
    r"解释|讲解|介绍一下|总结|分析一下|描述|告诉我|翻译|what\b|why\b|where\b|when\b|how\b|explain\b|describe\b|translate\b)", re.I,
)
_MENTION = re.compile(
    r"(?:什么意思|是什么意思|这个词怎么(?:读|说|写)|这句话怎么(?:读|说|翻译)|为何失败|是怎么回事|为什么会这样)[？?。！!]*$"
)
_CORRECT = re.compile(
    r"^(?:(?:你|你又|刚才|刚刚|又|还是|这次|一直|都|操作|根本|已经|我说的)[，,\s]*){0,6}"
    r"(?:错了|不对|不是[这那]|我说的是|我指的是|应该(?:点|选|按|输)|"
    r"(?:顺序|方向|位置|对象|目标|内容|左右|上下|弄|搞|拖|选|放)(?:弄|搞)?(?:反|错|颠倒)了|"
    r"(?:不是|不要|别|不要再)[^，,。；;！？\n]{1,32}[，,。；;]\s*(?:而?是|应该|改|换|要|请|选|点|用)|"
    r"(?:打开|输入|选择|点击|[按点输选搜找开做答])(?:错|偏|歪)(?:了|啦|对象|位置|地方)?|"
    r"没(?:打开|输入|选择|点击|[按点输选搜找开做答])(?:对|中|到)|"
    r"换成|改成|换一个|换旁边|换到|重新来|重来|(?:点|在|选)?[左右上下](?:边|面)(?:那|这)?|"
    r"往[左右上下]|再[低高快慢]一点|快一点|慢一点|wrong\b|no[, ]|instead\b)", re.I,
)
# Two-clause repairs can refer to an arbitrary attribute. Require both a
# negative assessment and an explicit replacement, outside literal content.
_REPAIR = re.compile(
    r"^(?:不是|别选|不要|[^，。；！？\n]{0,32}(?:错了|偏了|不对|反了))[^，。；！？\n]{0,30}"
    r"[，,。；;]\s*(?:我(?:说|指|想要)的是|应该|而?是|改(?:成|为|选)|换|往|向|请|用)"
)
_CONTROL = re.compile(
    r"^(?:打开|启动|关闭|关掉|点击|点|按|选择|选中|选第|双击|右键|拖|拉到|滚|翻到|"
    r"松开|快捷键|新建|删除|卸载|发送|提交|保存|切换|切到|最小化|最大化|执行|运行|重启|"
    r"播放|下一页|上一页|算|计算|回车|把|将|跳转|回到|刷新|设置|退出|截[屏图]|剪切|全选|撤销|撤回|全屏|恢复|"
    r"在.{1,28}(?:搜|查找|点击|打开|拖动|输入)|\d+\s*[加减乘除+*/-]|"
    r"(?:open|launch|search|find|click|drag|scroll|press|select|close|save)\b)", re.I,
)
_PAIRS = {'“': '”', '「': '」', '『': '』', '"': '"', '‘': '’'}


# Japanese puts the verb last, so these look at the end of the request instead of its start.
_KANA = re.compile(r"[\u3040-\u30ff]")
_JA_PREFIX = re.compile(
    r"^(?:qwen\s*dive|アシスタント|ねえ|ねぇ|あの|えっと|えーと|すみません|じゃあ|では|次に|それから|そして|まず|今度は)[\s、,。]*", re.I)
_JA_HERE = re.compile(r"^(?:この|今の|現在の|表示中の)(?:ページ|画面|サイト|ウィンドウ|アプリ)(?:の中|内|上)?(?:で|から|の)[、,\s]*")
_JA_ASK = r"(?:ください|下さい|くれ(?:る|ない|ますか|ませんか)?|もらえ(?:る|ますか|ませんか)|ほしい|欲しい|ちょうだい|お願い(?:します)?)?(?:ね|よ)?"
_JA_END = r"[\s。.!！]*$"
_JA_LITERAL = re.compile(rf"(?:と|を|に)(?:入力し|記入し|書い|書き込ん|打っ|打ち込ん|貼り付け|ペーストし|読み上げ|コピーし)[てで]{_JA_ASK}{_JA_END}")
_JA_CORRECT = re.compile(r"^(?:違う|違います|ちがう|間違|そうじゃな|そっちじゃな|それじゃな|そこじゃな|いや(?:[、,\s]|そ|隣|左|右|上|下))|(?:じゃ|では)なく(?:て)?|もっと[上下左右]|もう少し[上下左右]")
_JA_SEARCH = re.compile(rf"^(.+?)(?:を|と|について)?(?:検索し|調べ|探し)て(?:みて)?{_JA_ASK}{_JA_END}")
_JA_ELSEWHERE = re.compile(r"(?:ネット|ウェブ|web|ブラウザ|google|グーグル|youtube|ユーチューブ|サイト|アプリ)(?:で|から)", re.I)
_JA_EXPLAIN = re.compile(rf"(?:教え|説明し|解説し|要約し|まとめ|翻訳し|比較し)て{_JA_ASK}{_JA_END}")
_JA_ACTION = re.compile(rf"(?:[てで]{_JA_ASK}|(?:クリック|選択|検索|保存|削除|送信|再生|起動|終了|スクロール|コピー){_JA_ASK}){_JA_END}")
_JA_QUERY = re.compile(r"[?？]\s*$|か[。\s]*$|(?:何|なに|どこ|どう|なぜ|なんで|どうして|どれ|どの|いつ|誰|いくつ|いくら|とは|の意味)")


@dataclass(frozen=True)
class Request:
    kind: str
    query: str = ""
    current_view: bool = False


def _parse_japanese(body: str) -> Request:
    here = False
    while prefix := _JA_PREFIX.match(body):
        body = body[prefix.end():]
    if location := _JA_HERE.match(body):
        body, here = body[location.end():], True
    if _JA_LITERAL.search(body):
        return Request("literal")
    if _JA_CORRECT.search(body):
        return Request("correction")
    if _JA_EXPLAIN.search(body):
        return Request("question")
    if search := _JA_SEARCH.match(body):
        query = search[1].strip()
        if _JA_ELSEWHERE.search(query) or re.search(r"[てで][、,]", query):
            return Request("action")
        if len(query) >= 2 and _PAIRS.get(query[0]) == query[-1]:
            query = query[1:-1].strip()
        return Request("search", query, here)
    if _JA_ACTION.search(body):
        return Request("action")
    return Request("question" if _JA_QUERY.search(body) else "unclear")


def parse_request(text: str) -> Request:
    """Classify the leading speech act. Unclear speech may need model review."""
    body = text.strip(" \t，,。")
    if _KANA.search(body):
        return _parse_japanese(body)
    here = False
    for _ in range(12):
        if prefix := _PREFIX.match(body):
            body = body[prefix.end():]
        elif location := _HERE.match(body):
            body = body[location.end():]
            here = True
        else:
            break
    if _WEB.match(body):
        return Request("action")
    if search := _SEARCH.match(body):
        query = search[1].strip()
        if len(query) >= 2 and _PAIRS.get(query[0]) == query[-1]:
            query = query[1:-1].strip()
        return Request("search", query, here)
    if _LITERAL.match(body):
        return Request("literal")
    if _QUERY.match(body) or _MENTION.search(body):
        return Request("question")
    if body[:1] in _PAIRS:
        return Request("question" if any(c in body for c in "？?") else "unclear")
    if _CORRECT.match(body) or _REPAIR.match(body):
        return Request("correction")
    if _CONTROL.match(body):
        return Request("action")
    # Explicit UI scroll / locate-box / interact directives override casual fillers like "看看"
    if re.search(
        r"往下滑|往上滑|滑一滑|往下滚|往上滚|滚一滚|翻一下|找到.{0,12}(?:框|按钮|区|栏)|"
        r"评论一下|发(?:一条|个)?评论|点赞|收藏|点进|点开|刷.{0,10}朋友圈|发出去",
        body,
    ):
        return Request("correction" if re.search(r"好像|错了|不对|刚刚发的是|不是", body) else "action")
    if re.search(r"什么意思|什么|怎么|解释|哪[个里]|多少|几个|有没有|区别|对比|报错|帮我想|想个|看看|[？?]$", body):
        return Request("question")
    return Request("unclear")
