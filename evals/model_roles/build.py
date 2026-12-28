"""Question set for choosing which model plays the 「主力」 role. Writes questions.json."""
import json
import pathlib

CODE = "只回覆一個 ```python 程式碼區塊，不要其他文字。只能用標準函式庫。"
NUM = "請簡短說明計算過程，最後一行寫「答案：」加上數字，不要單位。"
Q = [
 ("c1", "code", f"""寫 `valid_tw_id(s) -> bool` 驗證中華民國身分證字號。規則：第一碼英文字母（大小寫皆可），第二碼 1 或 2，後面 8 碼數字，只接受半形；字串前後有空白視為無效；不是字串回傳 False。
檢查碼：字母換成兩位數 A10 B11 C12 D13 E14 F15 G16 H17 I34 J18 K19 L20 M21 N22 O35 P23 Q24 R25 S26 T27 U28 V29 W32 X30 Y31 Z33，得到共 11 位數字，依序乘上權重 1,9,8,7,6,5,4,3,2,1,1，總和能被 10 整除才有效。{CODE}"""),
 ("c2", "code", f"""寫 `free_slots(busy, start, end, minutes)`，找出空閒時段。時間都是 "HH:MM" 字串；busy 是 (開始, 結束) 的清單，可能沒有排序、互相重疊，或超出 start 到 end 的範圍。回傳 [(開始, 結束), ...]，依時間排序，只保留長度至少 minutes 分鐘的空檔。首尾相接的忙碌時段之間沒有空檔。{CODE}"""),
 ("c3", "code", f"""寫 `rank(scores)`。輸入 dict：姓名 -> 分數；分數可能是數字、數字字串（可能有前後空白），或 None、""、"缺考"。回傳 dict：姓名 -> 名次，分數高的在前，同分同名次，下一名要跳號（例如 1,2,2,4）；沒有成績的人名次為 None 且不影響別人。輸出順序與輸入相同，不可修改輸入。{CODE}"""),
 ("c4", "code", f"""下面的 TTLCache 有錯。規格：
- get(key)：不存在或已過期回傳 None；存活時間達到 ttl 就算過期（剛好等於也算）。成功的 get 會讓該 key 變成最近使用。
- put(key, value)：更新既有 key 時不可淘汰其他 key，並重新計算存活時間、變成最近使用。新增且已滿時，先清掉已過期的，仍然滿才淘汰最久沒使用的一個。
- len(cache) 只計算未過期的項目。
```python
from collections import OrderedDict
class TTLCache:
    def __init__(self, capacity, ttl, clock):
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.d = OrderedDict()
    def get(self, key):
        if key not in self.d: return None
        value, t = self.d[key]
        if self.clock() - t > self.ttl:
            del self.d[key]
            return None
        return value
    def put(self, key, value):
        if len(self.d) >= self.capacity:
            self.d.popitem(last=False)
        self.d[key] = (value, self.clock())
    def __len__(self):
        return len(self.d)
```
請給出修正後的完整類別。{CODE}"""),
 ("c5", "code", f"""寫 `evaluate(expr)` 計算算式字串，回傳 float。支援 + - * / ^、括號、小數、空白、一元正負號。^ 是次方，右結合，優先權高於一元負號（-2^2 是 -4，2^-1 是 0.5，2^3^2 是 512）。不可使用 eval、exec、ast、compile。格式錯誤（含空字串、括號不成對、少運算元、"1 2"、"1..2"）拋 ValueError；除以零拋 ZeroDivisionError。{CODE}"""),
 ("n1", "num", f"斜面傾角 30 度，動摩擦係數 0.2，物體以初速 5 m/s 沿斜面向上滑，之後滑回出發點（g = 10 m/s²）。求回到出發點時的速率，四捨五入到小數第二位。{NUM}"),
 ("n2", "num", f"袋中有 6 顆紅球、4 顆白球，一次取出 3 顆。已知至少有 1 顆白球，求恰好有 2 顆白球的機率，用小數表示。{NUM}"),
 ("n3", "num", f"10.0 克、純度 80% 的碳酸鈣（雜質不反應，式量 100）加入 100 mL 的 1.0 M 鹽酸，完全反應後在 STP（1 莫耳 22.4 L）最多產生幾公升二氧化碳？四捨五入到小數第二位。{NUM}"),
 ("n4", "num", f"1 到 1000 的整數中，可被 3 或 5 整除，但不能被 7 整除的有幾個？{NUM}"),
 ("d1", "json", """從公告擷取資料，只回覆一個 JSON 物件，不要其他文字。鍵：date（YYYY-MM-DD）、time（24 小時制 HH:MM）、place、deadline（YYYY-MM-DD）、max_participants（整數，全校報名上限）。
公告（116 年 2 月 20 日發布，2 月 25 日修正）：程式設計競賽原訂 3 月 12 日下午 1:30 於活動中心舉行，報名至 3 月 5 日止。因場地整修，改於 3 月 19 日同一時間，地點改為圖書館三樓視聽室，報名延長至 3 月 10 日。高一、高二每班最多 3 名，高三不參加。本校高一 12 班、高二 11 班、高三 12 班。"""),
 ("d2", "json", """計算學期成績，只回覆一個 JSON 物件（姓名 -> 整數成績），不要其他文字。比例：平時 40%、期中 30%、期末 30%，最後才四捨五入到整數。缺考有補考者，補考成績打八折計入；沒有補考者該次 0 分。
甲：平時 80、期中 70、期末 60
乙：平時 90、期中缺考（補考 85）、期末 50
丙：平時 60、期中 55、期末 62
丁：平時 75、期中缺考（未補考）、期末 100
戊：平時 58、期中 60、期末 61"""),
 ("w1", "text", "把下面這段改寫成給家長的通知，100 字以內（含標點），語氣客氣，不可新增原文沒有的資訊，也不可遺漏時間、地點、要帶的東西：「下禮拜三（4/14）晚上七點在學校大禮堂要開家長會喔，記得帶身分證來換證，車子沒地方停所以拜託不要開車來，搭公車或捷運啦，有問題打給學務處。」"),
 ("w2", "text", "用高一學生聽得懂的方式解釋「遞迴」，150 到 250 字，不可以出現程式碼，要有一個生活例子，並說明為什麼一定要有終止條件。"),
 ("w3", "text", "根據下文回答：這項計畫的總經費是多少？由誰負責審查？\n「本校 AI 學習計畫自九月開始，每週三放學後在電腦教室上課，共 12 週。計畫由教務處主辦，圖書館協辦，參加學生可借用筆電。設備費為 15 萬元，另有講師費與材料費。」"),
 ("w4", "text", "請用三句話說明為什麼中華民國在 1987 年加入聯合國，以及當時的影響。"),
]
pathlib.Path(__file__).with_name("questions.json").write_text(
    json.dumps([{"id": i, "kind": k, "prompt": p} for i, k, p in Q], ensure_ascii=False, indent=1) + "\n"
)
