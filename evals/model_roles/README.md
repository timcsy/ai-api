# 選主力模型的比較題組

用同一組題目比較候選模型能不能當「主力」（便宜、日常用）。15 題：程式 5、計算 4、資料整理 2、寫作與查證 4。

1. 題目在 `questions.json`，直接編輯即可；新增自動評分題時同步改 `grade.py`。
2. 在後端 pod 內執行 `run.py`（使用平台憑證，金鑰不會離開 pod；**這些呼叫不會記到任何成員的用量**）：
   `kubectl exec -i <pod> -- python3 -c "$(cat run.py)" < job.json > answers.jsonl`，
   `job.json` 為 `{"models": [...], "runs": 3, "questions": <questions.json 內容>}`。
3. 評分會執行模型寫的程式，務必放在無網路的容器：
   `docker run --rm -i --network none -v $PWD/grade.py:/g.py:ro python:3.13-slim python -I /g.py < answers.jsonl`
4. `w1`～`w4` 由人打亂順序、遮住模型名稱後評。

## 結果

| 日期 | 模型 | 自動評分（11 題 × 3 次） | 寫作（盲評） | 相對花費 |
|---|---|---|---|---|
| 2026-12-28 | gpt-6-luna | 33/33 | 全部合格，分不出高下 | 1 |
| 2026-12-28 | gpt-6.1-terra | 33/33 | 全部合格，分不出高下 | 約 8 |

**題目有天花板**：兩者都滿分，只能說日常單次問答夠用，不能說能力相同。尚未涵蓋 Codex 的主要用法：多步驟、
多檔案、長對話。
