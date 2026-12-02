# 藍原科技震撼人心

用來查看《藍色星原：旅謠》星臨圖誌裡，哪一隻星寵還有星結次數沒完成。

程式會自動點開圖鑑、讀取編號與右下角星結次數，最後整理成可搜尋、篩選、匯出的清單；並附帶整合式即時地圖。

> **Windows 10 / 11 · 免 Python · 免 BAT · 支援繁中／簡中／日文客戶端**

[下載最新 Release](https://github.com/liuli0806/BlueStarCodex/releases/latest) · [藍原科技震撼人心 v1.3.0](https://github.com/liuli0806/BlueStarCodex/releases/latest) · [原始碼建置](docs/BUILD_EXE.md) · [APbetterMap 致謝](ATTRIBUTION.md)

![總覽](shots/overview.png)

## 功能

### 掃描

- 自動掃描圖鑑：逐格點開星寵、讀取詳情、自動翻頁。
- 掃描前可選遊戲語言：**繁體中文 / 簡體中文 / 日本語 / English**；語言會套用到編號、星結次數、橫幅與重試 OCR。
- 日文客戶端自動匹配 `AzurPromiliaJP.exe`。
- 支援總圖鑑（6/7 欄）、星寵詳細、右下角小型圖鑑（8×3）三種畫面。
- 從總圖鑑開始會自動進入詳細、展開小型圖鑑，不需要先手動點星寵。
- 鎖定卡、已捉滿卡與 A 變體（`NO.12A`、`NO.61A` 等）皆有處理。
- 掃描中可按 **F8** 停止。

### 清單

- **總覽預設列出本地 wiki 全部星寵**；尚未掃描的星寵先顯示「未捕捉」，掃描成功後才更新為待完成／已領完／未讀取。
- 即使掃描跳過某一格、遇到黑屏或該星寵未解鎖，它仍會留在「未捕捉」清單中。
- 每隻星寵明確標示「剩餘次數」；0 次顯示「已領完」。
- 待完成／已領完／未讀取／未捕捉四種狀態。
- **手動更新**：詳細頁可直接修正剩餘次數；手動值標記為 manual，後續 OCR 未知不會覆蓋。
- **內建更新**：側欄／設定可直接檢查 GitHub Release、顯示大小、支援續傳下載官方 zip；下載完可一鍵關閉助手、由暫存 helper 解壓覆蓋並自動重啟，`data/` 會保留。
- **跳過已領完**：剩餘 0 次的星寵下次掃描直接跳過，不再點開；可在掃描中心關閉此選項。
- 可搜尋編號或名稱、排序、篩選、分頁。
- 支援 CSV 匯出、資料備份與掃描紀錄。
- 窄視窗自適應：星寵卡 3／2／1 欄切換，詳細面板可垂直捲動。

### 地圖

- 整合 [APbetterMap](https://github.com/KaCarl19/APbetterMap) 的即時定位、互動點位、路線與掃圖。
- 奇波圖標使用星寵頭像；已捕捉／星結完成有不同外框。
- 「未捕捉」篩選依圖鑑的已捕捉名單同步。
- 清除圖鑑紀錄後，地圖會立即重新載入名單。
- 懸浮小地圖路線沿線顯示方向箭頭，不必看到線尾才知道方向。
- 懸浮小地圖與主地圖共用圖層 filters 與 pin 圖示（頭像／捕捉狀態）。
- 弗利斯／新芽山谷預設路線圖 1：紅、黃、紫三條 8192 路線與方向箭頭。
- 地圖工具列「路線」提供 **路線格 1–6**：可隨時切換或選「關閉」；每格可獨立匯入 PNG/JPG 路線圖。
- 預設路線格：弗利斯 1–2、新芽山谷 1–3（掃圖／極簡／幻蝶影蝠定向），4–6 可自行添加。
- 地圖「路線」／「更多」可直接匯入／匯出目前路線圖，也可匯入／匯出自己繪製的路線 JSON。
- 圖鑑詳細頁提供「Wiki」與「我們的地圖」兩個入口。

![掃描中心](shots/scan.png)

![即時地圖](shots/map.png)

![圖鑑詳細與地圖按鈕](shots/detail.png)

## 系統需求

- Windows 10 / 11 64-bit
- 遊戲使用**視窗化**或**無邊框視窗**
- 解壓到**可寫入的資料夾**（例如桌面或 `D:\藍原科技震撼人心`），不要放在 `C:\Program Files`
- 若遊戲以管理員執行，助手也要用管理員執行
- 安裝對應的 **Windows OCR 語言包**

### Windows OCR 語言包（重要）

本程式使用 Windows 內建 `Windows.Media.Ocr`，不需要 PaddleOCR、Tesseract 或 Python。

**繁中玩家**

- Windows 11：設定 → 時間與語言 → 語言與地區 → 中文（繁體，香港）→ 語言選項 → **光學字元辨識**
- Windows 10：設定 → 時間與語言 → 語言 → 中文（繁體，香港）→ 選項 → **光學字元辨識**
- 只有台灣繁體 OCR 時，程式會嘗試 `zh-Hant-TW`

**日文玩家（必要）**

1. 設定 → 時間與語言 → 語言與地區 → 新增語言 → **日本語**
2. 日本語 → 語言選項 → 安裝／下載 **光學字元辨識（OCR）**
3. 回到助手，掃描中心選「日本語」再掃描

> 程式不會在缺少日文 OCR 時偷偷使用中文 OCR；會直接提示缺少語言包，避免產生錯誤資料。

可安裝完成後在 PowerShell 確認：

```powershell
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object LanguageTag
```

看到 `ja-JP` 即代表日文 OCR 已安裝。

## 下載與安裝

1. 到 [Releases](https://github.com/liuli0806/BlueStarCodex/releases/latest) 下載 `藍原科技震撼人心-v1.3.0-win64.zip`
2. 解壓縮到可寫入的資料夾
3. 執行 `藍原科技震撼人心.exe`

不需要 Python，也不需要 `.bat`。

第一次開啟即時地圖會在 `maps/cache/` 建立快取；掃描本身不需要網路，只有按「Wiki」開啟外部網站時才需要瀏覽器與網路。

## 使用流程

1. 開啟遊戲，進入 **星臨圖誌 → 圖鑑選擇**
2. 停在第 1 頁
3. 到助手 **掃描中心**，按「重新偵測」確認抓到遊戲視窗
4. 選擇正確的 **遊戲語言**
5. 按「更新預覽」，確認框線貼齊 8×3 卡片
6. 按 **自動掃描全部**
7. 掃描期間不要移動滑鼠或切換視窗
8. 回到 **總覽** 查看剩餘次數

如果只掃一隻，可停在該星寵詳細頁，按「掃描目前星寵（單隻）」。

## 日文版注意事項

- 圖鑑與詳細頁的日文皆支援，但**必須先安裝 Windows 日本語 OCR**。
- 支援 `残りあと4回`、`残D4回`、`すべて受け取りました` 等日文寫法。
- 沒有星結橫幅的星寵會標成「未讀取／無星結」，不會強行填入任務進度數字。
- 日文圖鑑會依 UI 縮放自動辨識 6/7 欄總圖鑑與 8×3 小型圖鑑。

## 判讀規則

主要資料來自星寵詳細頁：

| 遊戲畫面 | 助手記錄 |
|---|---|
| `還可獲得 4 次數獎勵` / `残りあと4回` | 剩餘 4 次 |
| `星結獎勵已全部領取完畢` / `すべて受け取りました` | 0 次，已領完 |
| 沒有星結橫幅 | 未讀取／無星結，不猜測 |
| 讀取失敗 | 保留上一次成功結果 |

名稱、圖片與捕捉地圖來自 [promilia.wiki](https://promilia.wiki/pet)（非官方資料站）。名稱只作顯示；配對與查圖以 `NO.xx` 編號為準。站點是簡體，建庫時以 OpenCC 轉成繁體。

## 安全與隱私

- 只做**螢幕截圖**與**模擬滑鼠點擊**。
- 不讀取遊戲記憶體、不修改遊戲檔案或存檔、不呼叫遊戲 API。
- 掃描時不連網；圖片與地圖資料已存在本機。
- 掃描紀錄只存在 `data/`，不會上傳。
- 自動操作仍有遊戲條款與防作弊風險，請自行評估。

## 資料位置

```text
data/
  codex.json          星寵掃描紀錄
  codex.backup.json   上一次備份
  settings.json       設定（含 OCR 語言）
  star_progress.json  已捕捉名單＋星結完成子集合
  portraits/          舊版截圖 fallback
  debug/              手動除錯截圖
maps/
  tiles/ poi/ native/  APbetterMap 地圖素材
  cache/               第一次載入時建立
```

總覽 → 設定 → 資料可以開啟資料夾、匯出 CSV、清除紀錄。清除只會刪除助手自己的掃描紀錄，不會動到遊戲；清除後地圖的未捕捉名單會同步。

## 已知限制

- 獨占全螢幕可能截到黑畫面，懸浮窗也無法疊加；請使用視窗化／無邊框。
- 遊戲與助手權限不同時，Windows 會攔截滑鼠點擊。
- 日文版沒有安裝日文 OCR 時無法正確掃描。
- 地圖第一次載入需要建立快取。
- APbetterMap 與地圖素材僅供非商業個人使用，請勿二次散布或用於商業用途。
- 遊戲改版後若 UI 位置大幅變動，可能需要重新校正座標。

## 疑難排解

| 症狀 | 處理 |
|---|---|
| 預覽全黑 | 改成無邊框／視窗化，不要使用獨占全螢幕 |
| 點擊沒反應 | 確認遊戲與助手權限相同，且遊戲在前景 |
| 找不到遊戲視窗 | 先開遊戲，再按「重新偵測」；JP 版程序是 `AzurPromiliaJP.exe` |
| 日文結果全部錯誤 | 安裝 Windows 日本語 OCR，掃描中心選「日本語」後重新掃描 |
| 缺少日文 OCR | 設定 → 語言與地區 → 日本語 → 語言選項 → 光學字元辨識 |
| 星結次數抓到任務數字 | 更新到 v1.3.0；已移除 `N回` 任務誤判並改用右下橫幅區域 |
| 清除紀錄後地圖沒變 | 更新到 v1.3.0；清除時會同步 `star_progress.json` |
| 掃描到某一格顯示「詳細頁消失」 | v1.3.0 會先等待載入；只有回到圖鑑才重開該卡，逾時才跳過該格 |
| 手動更新後被掃描覆蓋 | 手動值會保留；自動 OCR 未知不會覆蓋 manual 值 |
| 地圖空白／載入失敗 | 確認 `maps/tiles`、`maps/poi`、`maps/native` 存在 |
| 遊戲改版後點錯位置 | 座標集中在 `star_codex/vision.py`，需要重新校正 |

## 原始碼與建置

```powershell
python -m unittest discover -s tests -v
python test_mock_scan.py
```

主要檔案：

```text
app.py                     Tkinter UI 與掃描排程
star_codex/automation.py   Windows 視窗、滑鼠與掃描流程
star_codex/vision.py       畫面比例、分類與裁切
star_codex/ocr.py          Windows OCR 呼叫與解析
star_codex/store.py        紀錄合併、備份、CSV
star_codex/wiki.py         本地 wiki 圖庫
star_codex/map_panel.py    APbetterMap 嵌入
star_codex/bridge.py       星結進度共享檔
vendor/APbetterMap/        APbetterMap 原始碼
ocr_json.ps1               Windows.Media.Ocr PowerShell 橋接
tests/                     單元測試
```

EXE 建置請見 [docs/BUILD_EXE.md](docs/BUILD_EXE.md)。原始碼 clone 不含 `vendor/APbetterMap/maps/` 與 `data/`；Release EXE 已包含地圖素材。

## 授權與致謝

個人輔助工具，請勿用於自動化營利、代練或違反遊戲條款的行為。

即時地圖整合 **APbetterMap**（KaCarl19）原始碼；該專案沒有 LICENSE，作者僅同意非商業個人使用。地圖素材來自 B站 Wiki 與星原檔案室，請勿二次散布或用於商業用途。完整聲明見 [ATTRIBUTION.md](ATTRIBUTION.md)。

本程式與《藍色星原：旅謠》官方、promilia.wiki、B站 Wiki 均無關聯。

---

目前版本：**v1.3.0**
