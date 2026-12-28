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

**這一組有天花板**，兩者都滿分，只適合當「能不能用」的門檻；要分高下請用下面的 `hard/`。

## `hard/`：有鑑別度的多步驟題組

模型只有一個 shell 工具，在無網路的容器裡自己讀檔、寫程式、測試，結束後用隱藏測試按比例給分。模型呼叫經後端 pod
（`pod_proxy.py`），金鑰不會進容器。

```
docker build -t model-eval:local - <<< $'FROM python:3.13-slim-trixie\nRUN pip install -q pytest\nWORKDIR /work'
python hard/drive.py <pod> out.jsonl 3 4.5 regex,cron,sheet,library,puzzles azure/<slug>=<輸入,快取,輸出 每百萬 USD> ...
```

2026-12-28，每題 3 次：

| | gpt-6-luna | gpt-6.1-terra |
|---|---|---|
| 專案完全正確 | 6/12 | 12/12 |
| 隱藏測試平均通過率 | 約 98% | 100% |
| 計數題 | 14/18 | 16/18 |
| 專案總步數 | 150 | 96 |
| 專案總花費（含多繞的步數） | 1 | 約 5.3 |

luna 的失分都是漏掉少數邊界情況，沒有做不完或跑不動。其中 `x{,}`（2 次）題目沒有明講，寬鬆計為 8/12。
未涵蓋：很長的對話、大型既有專案、中文文件工作。題目公開在 repo，未來模型可能看過，定期換題。
