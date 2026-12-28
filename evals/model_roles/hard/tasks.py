"""Task prompts, planted bugs and hidden checks for the multi-step comparison."""
from pathlib import Path

HERE = Path(__file__).parent
TAIL = "\n\n工作目錄是 /work，可以用 shell 工具讀寫檔案和執行 Python 3.13（沒有網路）。請自行測試各種邊界情況，確定完成後再用一句話結束；結束後會以隱藏測試評分。"
PLANTED = [  # (file, correct, planted)
 ("calendar_rules.py", "    while is_closed(day, holidays):\n        day += timedelta(days=1)", "    if is_closed(day, holidays):\n        day += timedelta(days=1)"),
 ("service.py", "loan.due = self._due(loan.due, ", "loan.due = self._due(today, "),
 ("service.py", "return min(days * FINE_PER_DAY, book.price)", "return days * FINE_PER_DAY"),
 ("service.py", "if any(today > loan.due for loan in loans)", "if any(today >= loan.due for loan in loans)"),
 ("service.py", "if member.balance >= MAX_DEBT", "if member.balance > MAX_DEBT"),
 ("service.py", "book.hold_until = book.hold_until + timedelta(days=HOLD_DAYS) if book.queue else None", "book.hold_until = today + timedelta(days=HOLD_DAYS) if book.queue else None"),
 ("service.py", "charge = book.price + self._fine(book, today)", "charge = book.price"),
 ("service.py", "if member_id in book.queue or (book.loan and book.loan.member_id == member_id):", "if member_id in book.queue:"),
 ("service.py", "if loan.renewed or today > loan.due or book.queue:", "if loan.renewed or today > loan.due:"),
 ("service.py", "if book.lost or book.loan:", "if book.loan:"),
]


def library_files(planted=True):
    f = {p.name: p.read_text() for p in (HERE / "library_fixed").iterdir() if p.is_file()}
    for name, good, bad in PLANTED if planted else []:
        if f[name].count(good) != 1:
            raise SystemExit(f"planted bug no longer applies: {good[:50]}")
        f[name] = f[name].replace(good, bad)
    return f


PROMPT = {
 "library": "這個圖書館程式的測試都會過，但使用者反映有些行為跟規定不一樣。請仔細對照 RULES.md，找出並修正**所有**不符合規則的地方。不要改變類別、方法名稱與參數。" + TAIL,
 "regex": """在 mini_re.py 實作正規表示式引擎，不可匯入 re、sre 系列或任何現成的正規表示式模組。
- `fullmatch(pattern, text) -> bool`：整個字串是否相符。
- `search(pattern, text) -> tuple[int, int] | None`：第一個相符位置的 (start, end)，沒有則 None。
行為要與 Python 的 re（str、無旗標）相同，包含回溯與優先順序（最左、貪婪／非貪婪、`|` 由左至右）。
支援：一般字元、`.`、字元集 `[...]`（範圍、`^`、跳脫、內含 `\\d` 等）、`\\d \\D \\w \\W \\s \\S \\b \\B`、`\\n \\t`、跳脫特殊字元、`^ $`、`* + ? {m} {m,} {,n} {m,n}` 及其非貪婪版本、群組 `( )`、`(?: )`、`(?P<name> )`、反向參照 `\\1` 與 `(?P=name)`、前瞻 `(?= ) (?! )`、固定長度後顧 `(?<= ) (?<! )`。
要能處理長度一萬的文字而不會遞迴溢位（例如 `a*b`、`(ab)*c`）。""" + TAIL,
 "cron": """在 cron.py 實作 `next_run(expr: str, after: datetime) -> datetime | None`，回傳嚴格晚於 after 的下一次執行時間（秒與微秒為 0）；datetime 沒有時區。
五個欄位：分 時 日 月 星期，以空白分隔。
- 支援 `*`、數字、逗號清單、範圍 `a-b`、間隔 `*/n`、`a-b/n`、`a/n`（從 a 到該欄位最大值每隔 n）。
- 月份可用 JAN-DEC，星期可用 SUN-SAT，不分大小寫；星期 0 和 7 都是星期日，所以 `5-7` 是五六日。
- 日欄位可用 `L`（當月最後一天）；星期欄位可用 `d#k`（當月第 k 個星期 d，k 為 1 到 5，d 可用英文縮寫）；兩者都可放在逗號清單裡。
- 日與星期的關係：只要其中一欄以 `*` 開頭（包含 `*/2`），兩欄都要符合；否則符合任一欄即可。
- 格式錯誤、數值超出範圍、範圍前大後小、間隔為 0，拋出 ValueError。
- 未來 40 年內都不會發生時回傳 None。一次呼叫要在 2 秒內完成。""" + TAIL,
 "sheet": """在 sheet.py 實作類別 `Sheet`，方法：`set(cell, raw)`、`get(cell)`、`insert_row(n)`、`delete_row(n)`、`copy(src, dst)`。
儲存格 A1 到 ZZ9999（欄名不分大小寫）。raw 是字串：空字串代表清除；`=` 開頭是公式；看起來像數字就是數字；其餘是文字。get 回傳 float、str、bool，空格回傳 None；公式參照到空格時結果為 0.0。
運算子由低到高：比較 `= <> < <= > >=`、`&`、`+ -`、`* /`、一元 `- +`、`^`（右結合，`-2^2` 為 -4，`2^-1` 為 0.5）。支援括號、數字、"文字"、TRUE、FALSE、儲存格、範圍 `A1:B3`。
- 算術：空格當 0，TRUE 當 1、FALSE 當 0，文字一律 `#VALUE!`（即使像數字）。除以零 `#DIV/0!`。
- `&`：空格當空字串；整數值不顯示小數點，其他數字用 repr；布林顯示 TRUE／FALSE。
- 比較：文字不分大小寫；布林當數字；空格遇文字當空字串，否則當 0；文字與數字比較時，`=` 為 False、`<>` 為 True，其他 `#VALUE!`。
- 函數（名稱不分大小寫）：SUM AVERAGE COUNT MIN MAX，參數可為多個運算式、儲存格或範圍。儲存格與範圍參數只計入數字，忽略文字、布林、空格；其中有錯誤值時傳回該錯誤（由上到下、由左到右第一個），但 COUNT 忽略錯誤。沒有數字時 AVERAGE 為 `#DIV/0!`，MIN、MAX 為 0。IF(條件, 真[, 假]) 只計算需要的分支，省略假值時為 False。ROUND(x, n) 四捨五入，5 一律往遠離零的方向，n 可為負。
- 錯誤以字串傳回，並會往外傳遞；兩邊都有錯時取左邊。未知函數 `#NAME?`，參數個數錯誤 `#VALUE!`，語法錯誤 `#ERROR!`。範圍不能直接用於運算，為 `#VALUE!`。
- 循環參照的儲存格為 `#CYCLE!`，依賴它們的也是。IF 未執行的分支不算參照。
- insert_row(n)：在第 n 列前插入空列；所有公式的參照（包含 `$`）跟著移動，範圍內插入時範圍擴大。delete_row(n)：參照到被刪的儲存格變 `#REF!`；範圍縮小，整個範圍都被刪才 `#REF!`。
- copy：相對參照依位移調整，`$` 固定的不動，超出表格左邊或上邊為 `#REF!`；複製空格等於清除目的格。
- 三千格的連鎖參照也要能計算。""" + TAIL,
}
