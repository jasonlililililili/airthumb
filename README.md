# AirThumb

AirThumb 是一個輕量、文字優先的 iOS / Android 手機控制框架。它讓 AI 和 CLI
操作「編號後的可互動元素」，而不是逐步傳送高解析度截圖並猜測座標。

核心設計：

- 常駐 Daemon 維持 WDA session、元素編號表與 iOS MJPEG 最新畫面。
- iPhone 使用 WebDriverAgent。
- Android 使用 ADB host daemon 與 `uiautomator`。
- 原始 UI Tree 只在本地解析；對外只輸出剪枝後的短清單。
- 每次 `observe` 產生 `generation`，防止使用過期編號誤點。
- Recipe 先走確定性 selector；只有找不到目標時才需要 AI 介入。
- 付款、購買或 Apple Pay 操作預設拒絕，必須帶明確的人工批准。
- Daemon / WDA / ADB 核心只使用 Python 標準庫；僅 Visual Fallback 使用
  輕量 Pillow，不需要 FastAPI、Redis 或資料庫。

## 安裝

AirThumb **不會發佈到 PyPI**。請直接從這個 repository 在本機安裝，並使用
Python 3.11 或以上版本。

### 方式一：一般使用者

這是一般建議方式。先 clone repository：

```powershell
git clone https://github.com/jasonlililililili/airthumb.git
cd airthumb
```

建立設定：

```powershell
Copy-Item airthumb.example.json airthumb.json
# 編輯 airthumb.json，填入 WDA / ADB 裝置地址
```

安裝 package：

```powershell
python -m pip install .
```

把設定與 recipes 安裝到目前 Windows 使用者的設定目錄：

```powershell
airthumb init-config --source .\airthumb.json
```

之後可移出 `airthumb` repository 目錄，亦可在任何目錄執行：

```powershell
cd C:\tmp
airthumb status
```

若 Windows Store Python 的 Scripts 目錄不在 `PATH`，使用等價指令：

```powershell
python -m airthumb status
```

普通安裝會把 AirThumb 複製到 Python site-packages。之後刪除或搬移 clone
directory，client 仍可使用；若要更新，需要重新拉取並執行：

```powershell
git pull
python -m pip install --upgrade .
```

解除安裝：

```powershell
python -m pip uninstall airthumb
```

### 方式二：開發者／修改程式時

使用 editable install：

```powershell
git clone https://github.com/jasonlililililili/airthumb.git
cd airthumb
python -m pip install -e .
```

修改 repository 內的 Python 程式後會立即生效，不需要重新安裝。但
editable install 只建立到原始碼目錄的連結；**不能刪除或搬移 clone
directory**，否則 `python -m airthumb` 無法找到 module。

### 直接從 Git URL 安裝

本機已有 Git 和 Python 時，也可以跳過手動 `git clone`：

```powershell
python -m pip install "git+https://github.com/jasonlililililili/airthumb.git"
```

這會安裝程式碼，但不會替使用者產生裝置設定。仍需準備
`airthumb.json`，或只使用明確 URL 的純 client 模式：

```powershell
airthumb status --url http://127.0.0.1:18100
```

## 快速開始

完成上述安裝與設定後：

1. 啟動獨立背景 Daemon：

```powershell
python -m airthumb start
```

3. 在另一個終端執行：

```powershell
python -m airthumb status --json
python -m airthumb observe --device iphone
python -m airthumb observe --device android
python -m airthumb tap 5 --device iphone
python -m airthumb replace 8 "120" --device iphone
python -m airthumb home --device android
```

## 從其他目錄使用

安裝一次後，客戶端不需要綁定在 AirThumb 原始碼目錄。設定探索順序是：

1. `--config <path>`
2. `AIRTHUMB_CONFIG`
3. 當前目錄 `airthumb.json`
4. 使用者目錄設定：
   - Windows：`%APPDATA%\AirThumb\airthumb.json`
   - Linux/macOS：`$XDG_CONFIG_HOME/AirThumb/airthumb.json`，未設定時使用
     `~/.config/AirThumb/airthumb.json`

把現有設定安裝到使用者目錄：

```powershell
airthumb init-config --source C:\dev\AI-TestKit\AirThumb\airthumb.json
```

之後可從任意目錄執行：

```powershell
cd C:\tmp
airthumb status
airthumb observe --device iphone
```

已有明確 Daemon URL 時，甚至不需要設定檔：

```powershell
airthumb status --url http://127.0.0.1:18100
```

也可使用環境變數：

```powershell
$env:AIRTHUMB_URL = "http://127.0.0.1:18100"
airthumb status
```

`--url` / `AIRTHUMB_URL` 適合純 client。`serve`、`start` 與自動啟動仍需要
找到裝置設定，因為它們必須知道 WDA/ADB 連線資料。

Android 一般只需設定 `adbPath`：

```json
{
  "adbPath": "C:\\dev\\adb\\platform-tools\\adb.exe"
}
```

若 ADB 由 wrapper / package runner 啟動，優先使用 list 型別的
`adbCommand`，每個項目都是一個固定 argument：

```json
{
  "adbCommand": ["npx", "adb-qr"]
}
```

`adbCommand` 會覆蓋 `adbPath`。舊設定仍可兼容 command string：

```json
{
  "adbPath": "npx adb-qr"
}
```

程式不會使用 `shell=True`；含空格的 executable 應加引號，例如
`"C:\\Program Files\\Android\\adb.exe" -H 127.0.0.1`。

Daemon 預設只綁定 `127.0.0.1:18100`。

一般 CLI 指令若遇到 `WinError 10061`，會自動啟動本機 Daemon、等待
`/healthz` 就緒後重試一次。這適用於正常重新開機、登入後第一次呼叫、
Daemon 意外退出或開發期間執行 `shutdown` 的情況。

```powershell
python -m airthumb status
```

## PowerShell Tab Completion

產生 PowerShell completion script：

```powershell
airthumb completion powershell
```

安裝到目前 PowerShell profile：

```powershell
airthumb completion powershell --install --profile "$PROFILE"
```

重新載入：

```powershell
. $PROFILE
```

之後按 Tab 可補完：

- 子命令：`airthumb sta<Tab>`
- 參數：`airthumb status --dev<Tab>`
- 裝置：`airthumb observe --device <Tab>`
- API operation：`airthumb api-help act<Tab>`
- schema type：`airthumb schema Obs<Tab>`
- recipe：`airthumb recipe <Tab>`
- swipe / visual cell：`airthumb swipe <Tab>`

completion 會同時註冊：

- `airthumb`
- `airthumb.exe`
- `python -m airthumb`
- `python3 -m airthumb`
- `py -m airthumb`

移除 profile 註冊：

```powershell
airthumb completion powershell --uninstall --profile "$PROFILE"
```

安裝器只修改指定的 profile，並將完成腳本內嵌在 marker block 內；不依賴額外
腳本檔案，因此兼容 Windows Store Python 的 AppData virtualization。

## Copilot Agent Skill

repository 內包含 AirThumb 的 agent skill：

```text
.github/skills/airthumb/SKILL.md
```

支援 repository skill discovery 的 Copilot agent 會在此 workspace 內直接
發現它。若希望所有 repository/workspace 的 agent 都使用，可安裝成目前
使用者的全域 skill：

```powershell
$skillDirectory = Join-Path $HOME ".copilot\skills\airthumb"
New-Item -ItemType Directory -Path $skillDirectory -Force | Out-Null
Copy-Item ".github\skills\airthumb\SKILL.md" `
  (Join-Path $skillDirectory "SKILL.md") -Force
```

skill 會引導 agent：

- 以 AirThumb 作為唯一手機控制 client
- 優先使用 compact UI observation 與 element index
- 只在 UI Tree 不足時使用九宮格 visual fallback
- 不直接猜 Retina 截圖座標
- 付款前要求明確使用者確認
- 動作後以可觀察狀態驗證結果

若 agent 平台需要額外的全域觸發 instruction，可加入：

```text
When a task requires mobile-device inspection or control, use the airthumb
skill and prefer AirThumb over direct WDA or ADB commands.
```

若不希望 CLI 自動啟動，可加入 `--no-auto-start`；亦可在
`daemon.autoStart` 設為 `false`。

需要保留前景日誌時才使用：

```powershell
python -m airthumb serve
```

如果希望使用 `airthumb` 指令而不是 `python -m airthumb`：

```powershell
python -m pip install -e .
```

## 設定

```json
{
  "daemon": {
    "host": "127.0.0.1",
    "port": 18100,
    "autoStart": true
  },
  "defaultDevice": "iphone",
  "maxElements": 100,
  "devices": {
    "iphone": {
      "type": "wda",
      "baseUrl": "http://192.0.2.10:8100",
      "mjpegUrl": "http://192.0.2.10:9100",
      "snapshotMaxDepth": 20
    },
    "android": {
      "type": "adb",
      "serial": "192.0.2.20:5555",
      "adbPath": "adb",
      "adbTransport": "auto",
      "backend": "auto"
    }
  }
}
```

`mjpegUrl` 可省略。沒有可用的 MJPEG server 時，AirThumb 會回退至 WDA
`/screenshot`，不影響 UI Tree 操作。

iPhone 的 `snapshotMaxDepth` 未設定時預設為 20。它比 25 明顯縮短 WDA
source 擷取時間，但可能不包含非常深層的 StaticText；若 automation 依賴
深層元素，請為該裝置明確設定 25。

Android 支援兩種低層加速選項（均無外部依賴，且不自動安裝 APK）：

- `adbTransport`：`auto`（預設）、`tcp` 或 `subprocess`。使用標準 `adb`
  時預設優先透過本機 ADB TCP host protocol（`127.0.0.1:5037`，可用
  `adbHost` / `adbPort` 覆寫）通訊，省去每次啟動 `adb.exe` 的開銷；若本機
  ADB server 無法連線則自動回退至 subprocess。
- `backend`：`auto`（預設）、`adb` 或 `uiautomator2`。在 `auto` 模式下，
  AirThumb 會探測裝置上既有的 UIAutomator2 server（預設轉發裝置 port
  `6790`，亦可用 `uiautomator2Port` 或 `uiautomator2Url` 指定），只有在
  `/status`、建立 session 與一次實際 hierarchy XML 讀取全部成功後才升級至
  `uiautomator2`；失敗則透明回退至 ADB 並進入冷卻期（預設 45 秒，可用
  `uiautomator2RetryCooldown` 調整）。若 UA2 回傳空 UI tree，會與原生 ADB
  比較一次，僅在 ADB 確實找到元素時才改用 ADB 結果並於 `status` 記錄
  `compatibilityWarning`。`observe` 與 `status` 的回傳均包含診斷用
  `backend` 欄位。
- **Android MJPEG 自動串流**：當 UIAutomator2 握手成功時，AirThumb 會透過
  `GET /session/{id}/appium/settings` 自動讀取裝置端的 `mjpegServerPort`
  （預設 7810，亦可透過 `uiautomator2MjpegPort`、`mjpegUrl` 覆寫，或設
  `mjpegEnabled: false` 停用），並透過 `adb forward` 接上背景 MJPEG 串流；
  截圖時優先直接回傳最新快取 JPEG，若串流尚未就緒或畫面逾時則無縫回退至
  ADB TCP `screencap`。可在 `airthumb status --json` 的
  `devices.android.airthumb.mjpeg` 查看連線狀態、幀數與 `devicePort`。

如需在 Android 裝置上明確授權安裝並啟動官方 UIAutomator2 server：

```powershell
python -m airthumb setup-ua2 --device android
```

已安裝過 APK、只需重新啟動服務時，可加上 `--start-only`；離線環境可用
`--server-apk` 與 `--test-apk` 指定本機檔案。

如需增加本機存取權杖，可在 `daemon.token` 設定字串；CLI 可用
`--token` 或 `AIRTHUMB_TOKEN` 傳入。

### 設定檔離線 JSON Schema（IntelliSense 自動補全）

AirThumb 將對應版本的離線 Schema 隨套件打包於
`airthumb/airthumb.schema.json`（不依賴線上 URL，避免版本漂移）：

- 在本 repository 內編輯 `airthumb.json` 或 `airthumb.example.json` 時，
  `.vscode/settings.json` 已自動綁定 Schema，直接按 `Ctrl + Space` 即可取得
  欄位補全與說明。
- 執行 `airthumb init-config` 時，會一併將對應版本的 `airthumb.schema.json`
  複製至使用者設定目錄，並在 `airthumb.json` 自動填入
  `"$schema": "./airthumb.schema.json"`，離線環境亦可補全與驗證。
- 亦可隨時執行 `airthumb schema AirThumbConfig` 檢視目前安裝版本的設定 Schema。

## Observe 輸出

`observe` 回傳短清單與每一項的中心座標快取：

```text
device=iphone app=com.octopuscards.octopus generation=18 screen=a13f2bcae1d0
[1] Button "Close"
[2] TextField "Top-up amount" value="120"
[3] StaticText "HKD 170.0"
[4] Button "用Apple Pay付款"
```

CLI 顯示編號和文字；`--json` 才包含 bounds、center 與 selector 資訊。

## 動作

可執行的操作：

- `tap <id>`
- `type <id> <text>`
- `replace <id> <text>`
- `home`
- `back`
- `swipe up|down|left|right`
- `wait <text>`
- `launch <app-id>`
- `tap-point <x> <y>`
- `tap-cell <1-9>`

這些普通 action 預設沿用自動 refresh 行為。可加 `--no-refresh`，在已知後續
畫面不需要立即驗證或即將執行批次時避免一次完整 observe；需要明確重新擷取
時則可加 `--refresh`：

```powershell
python -m airthumb replace 8 "120" --device iphone --no-refresh
python -m airthumb tap 9 --device iphone --no-refresh
python -m airthumb observe --device iphone
```

動作批次可直接使用 HTTP API：

```json
{
  "device": "iphone",
  "generation": 18,
  "refresh": false,
  "actions": [
    {
      "op": "replace",
      "id": 2,
      "text": "120"
    }
  ]
}
```

設定 `refresh: false` 會保留現有元素快取，避免一次 tap 後再次擷取完整
`/source`。批次只會在全部 action 結束後最多 refresh 一次；完成並進入新頁面
後，也可以自行再呼叫一次 `observe`。

## 直接座標

`tap` 不依賴 UI Tree 時，可以直接使用裝置 viewport 座標：

```json
{
  "device": "iphone",
  "refresh": false,
  "actions": [
    {
      "op": "tap",
      "point": [196, 426]
    }
  ]
}
```

CLI：

```powershell
python -m airthumb tap-point 196 426 --device iphone
```

`point` 使用 WDA / ADB 的 viewport 座標，不是 Retina 截圖的像素座標。
AirThumb 會檢查點是否在目前 viewport 內；若畫面沒有 UI Tree，這個操作也不會先執行 `/source`。

viewport 資訊會短暫快取兩秒，以避免同一批操作重複查詢；裝置旋轉後最多等待
此期限即會重新取得尺寸。

## 九宮格 Visual Fallback

沒有 UI Tree、accessibility label 或 Flutter / Canvas 元件無法辨識時，可用
遞迴九宮格：

1. 重設 visual state：

```powershell
python -m airthumb visual-reset --device iphone --grid 3
```

2. 取得有 1–9 標記的螢幕：

```powershell
python -m airthumb visual-screenshot --device iphone --out visual.jpg
```

3. AI 選擇格子後，持續放大：

```powershell
python -m airthumb visual-zoom 5 --device iphone
python -m airthumb visual-screenshot --device iphone --out visual-2.jpg
python -m airthumb visual-zoom 2 --device iphone
```

4. 格子已覆蓋目標按鈕後，點擊目前格中心：

```powershell
python -m airthumb tap-cell 5 --device iphone
```

REST 對應 API：

```text
POST /v1/visual
GET  /v1/visual/state?device=iphone
GET  /v1/visual/screenshot?device=iphone
```

`VisualRequest`：

```json
{
  "device": "iphone",
  "op": "zoom",
  "cell": 5
}
```

`op` 可為 `reset`、`zoom`、`undo`。`tap-cell` 最終由 Daemon 將正規化區域
轉換成 viewport 座標，不需要 AI 直接計算 Retina 像素。

也可對單次完整截圖加格線或指定 normalized region：

```text
GET /v1/screenshot?device=iphone&grid=3
GET /v1/screenshot?device=iphone&grid=3&region=0,0,0.5,0.5
GET /v1/screenshot?device=iphone&maxEdge=960
```

## Recipe

Recipe 放在 `recipes/*.json`：

```json
{
  "id": "return-home",
  "steps": [
    {
      "op": "home",
      "refresh": true
    }
  ]
}
```

列出與執行：

```powershell
python -m airthumb recipes
python -m airthumb recipe return-home --device android
```

Recipe 預設只在最後 refresh 一次；單一步驟若有明確 `"refresh": true`，仍可
立即更新畫面後再執行後續步驟。CLI 可用 `--no-refresh` 完全保留最後的元素
快取，API 的 recipe request 亦支援 `"refresh": false`。

Selector 優先使用文字、accessibility label、resource ID、type 或 ancestor
資訊，不建議保存絕對座標。

## 付款安全

AirThumb 不會模擬 iPhone 側邊按鈕或生物認證。以下 action 會被 policy
阻擋，除非 API 明確傳入 `approvePayment: true`：

- 風險標記為 `payment`、`purchase` 或 `financial`
- `requiresHumanApproval: true`
- selector / label 包含 Apple Pay、Payment、付款、支付等內容

建議流程：

1. AI 建立付款面板。
2. Daemon 重新讀取付款對象、貨幣、金額與卡片尾號。
3. 如與預期不符立即停止。
4. 使用者明確批准。
5. 由使用者完成實體按鈕與生物認證。
6. Daemon 只查詢結果，不重複提交。

## HTTP API

- `GET /v1/status`
- `GET /healthz`
- `GET /v1/devices`
- `GET /v1/observe?device=iphone`
- `GET /v1/screenshot?device=iphone`
- `POST /v1/actions`
- `POST /v1/wait`
- `GET /v1/recipes`
- `POST /v1/recipes/{name}`
- `POST /v1/shutdown`

MCP layer 應只轉發這些 localhost API，不可自行維護裝置 session 或元素表。

## API Help 與型別查詢

完整 OpenAPI 3.1：

```powershell
python -m airthumb openapi > openapi.json
```

查詢 API 索引：

```powershell
python -m airthumb api-help
```

查詢單一 operation：

```powershell
python -m airthumb api-help actions
python -m airthumb api-help wait
python -m airthumb api-help recipe-run
```

查詢單一 request/response type：

```powershell
python -m airthumb api-help Observation
python -m airthumb schema ActionsRequest
python -m airthumb schema Observation
```

加上 `--json` 可取得穩定的機器可讀輸出：

```powershell
python -m airthumb api-help actions --json
python -m airthumb schema Action --json
```

REST 介面相同：

- `GET /v1/help`
- `GET /v1/help/{topic}`
- `GET /v1/schema/{name}`
- `GET /openapi.json`

每個 operation 都標明：

- HTTP method 與 path
- request type
- response type
- JSON example
- safety 類別，例如 `read-only`、`mutating`、`payment-guarded`

## 測試

```powershell
python -m compileall -q airthumb tests
python -m unittest discover -s tests -v
```

目前測試涵蓋：

- iOS / Android UI Tree 剪枝
- 元素編號與中心點
- stale generation 拒絕
- 文字輸入
- MJPEG frame 解析
- Recipe 付款硬閘門
- OpenAPI operation/type 覆蓋
