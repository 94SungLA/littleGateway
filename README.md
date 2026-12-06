# littleGateway

littleGateway 是為 Raspberry Pi 子網路閘道設計的自架監控後台。它從 Linux 和 Tailscale 收集指標，透過 WebSocket 更新 React 儀表板，並保存每個介面的 SQLite 流量統計。正式環境由非 root 的 FastAPI 提供 SPA 與 API，透過 Tailscale Serve 發布 Tailnet 私有 HTTPS。

## 功能

| 頁面 | 內容 |
| --- | --- |
| Overview | 健康、資源使用率、流量、拓撲、各項檢查和近期事件 |
| Network | 介面、位址、速率、封包計數器、DHCP、預設路由及 IPv4/IPv6 路由表 |
| Tailscale | 節點身分、Peers、DERP、DNS、出口節點與本機宣告的路由 |
| Traffic | 每介面即時與歷史流量、每小時至 30 天視圖、UTC 日／月統計 |
| Speed Test | Tailscale、Internet、LAN 網路測速、趨勢與 CSV |
| System | 硬體、核心、儲存、交換空間、韌體降頻旗標與 systemd 狀態 |
| Diagnostics | 固定命令、個別授權的目標、超時、輸出上限、限流與稽核 |
| Logs | 儀表板、Tailscale、系統警告、健康轉移及管理操作，支援搜尋、時間與等級篩選 |
| Settings | 儀表板名稱、中英介面、主題、採樣、保留、警示門檻和站內通知 |

## 開發與測試

準備 Python 3.11+、Node.js 22.12+ 與 npm。在開發機編譯前端，Raspberry Pi 只收到已編譯的靜態資產。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m pytest -q
.venv/bin/ruff check backend agent deploy tests
```

以同一個來源測試正式前端與真實本機指標。

```sh
.venv/bin/python -m backend --dev --port 8769 --database /tmp/littlegateway-dev.sqlite3
```

於另一個終端執行 Chromium 測試。可用環境變數 `CHROMIUM_EXECUTABLE` 指定已安裝的 Chrome，或使用 Playwright 自帶的 Chromium。

```sh
cd frontend
npx playwright install chromium
npm run test:ui
```

開發模式只綁定本機，並明確標示開發身分。它會讀取目前主機的真實指標，Linux 專屬資料在其他系統上視可用性呈現。開發環境可用 `npm --prefix frontend run dev` 啟用 Vite 熱更新，此時後端使用預設的 8080。

## 安裝與發布

支援已加入 Tailnet 的 Debian 12 ARM64 裝置。確認 Tailscale 已運行、MagicDNS 提供 `.ts.net` 名稱，以及 Tailnet 已允許 Serve HTTPS 憑證。若 Tailnet 尚未啟用 HTTPS，由管理員自行同意並在 Tailscale 管理介面設定。申請公用 CA 的憑證時，完整裝置 DNS 名稱會寫入公開的憑證透明度紀錄。網站的存取仍受 Tailnet 政策與應用程式身分白名單限制。 [Tailscale Serve 文件](https://tailscale.com/docs/features/tailscale-serve) [Tailscale 憑證說明](https://tailscale.com/docs/how-to/set-up-https-certificates)

在開發機製作傳輸用的壓縮檔。

```sh
npm --prefix frontend ci
npm --prefix frontend run build
bash scripts/create-release.sh /tmp/littlegateway-release.tar.gz
scp /tmp/littlegateway-release.tar.gz HOST:/tmp/
ssh HOST
```

在目標主機解開後安裝。請在 SSH 與 sudo 的提示中直接輸入認證資料。用實際的 Tailnet 使用者登入名稱取代 `operator@example.invalid`。

```sh
release_dir=$(mktemp -d /tmp/littlegateway-release.XXXXXXXX)
tar -xzf /tmp/littlegateway-release.tar.gz -C "$release_dir"
cd "$release_dir"
sudo bash install.sh --admin operator@example.invalid
sudo /opt/littlegateway/current/deploy/serve.sh enable
sudo bash scripts/verify-host.sh --inspect
```

如果主機需要 Python venv、`iproute2`、`curl`、Ping 和 Traceroute，可在安裝時加入 `--install-deps`，只安裝指定的套件。Raspberry Pi 的 `vcgencmd` 由作業系統或韌體套件提供。有權限與裝置支援時會顯示目前及歷史旗標。

安裝時檢查既有 Serve 設定和 8080 的監聽情形。若 8080 有其他服務，會顯示監聽程序，並從候選 loopback 連接埠挑選可用者。Serve 發布預設使用空閒的 443，依序備援 8443、9443、10443、11443，也可用 `--https-port` 指定空閒的 HTTPS 埠。發布指令印出實際 URL，請用白名單中的 Tailnet 身分開啟。若另一位操作人員同時編輯 Serve 設定，應協調各自的變更時段。

安裝在 `/opt/littlegateway/current`，設定在 `/etc/littlegateway/config.yaml`，資料在 `/var/lib/littlegateway`，更新前備份在 `/var/backups/littlegateway`。應用程式設定檔由 root 管理，請存放於裝置，版本庫僅提供 [設定範例](config.example.yaml)。

## 設定、更新與回滾

`admins` 與 `viewers` 使用 Tailscale Serve 提供的登入名稱。Viewer 可以讀取監控，管理員可以更改儀表板偏好與執行診斷。操作員可在主機設定 `target_list` 指定個別目標與允許的測試。校內目標只有確認可探測後才加入，並以 `campus: true` 啟用背景 ICMP。校園資源未設定時標記為「尚未驗證」。診斷不接受任意主機、CIDR 或任意指令。

更新時重新編譯、打包、傳輸，再執行 `sudo bash install.sh`。安裝器儲存設定、既有 Serve 快照、systemd 單元和 SQLite 一致性備份，切換版本後驗證服務和 HTTP readiness。如果部署失敗，安裝器回復前一個版本及屬於 littleGateway 的設定與服務狀態。既有 Serve 端點可重複執行 `serve.sh enable` 以核對其狀態。若所有權標記與 Serve 的實際設定不符，先檢查現況再繼續。

```sh
sudo systemctl status littlegateway.service littlegateway-agent.service
sudo systemctl restart littlegateway.service
sudo journalctl -u littlegateway.service -n 80 --no-pager
sudo bash /opt/littlegateway/current/scripts/verify-host.sh --cycle-dashboard
```

`--cycle-dashboard` 先保存現行 Tailscale 偏好、程序 PID 和 IPv4 forwarding，停啟儀表板後核對。完整重開機驗收須由管理員另行安排。可先透過 `systemctl show` 檢查 RSS、CPU 與執行帳號，再透過 HTTPS 的 `/api/status` 和 `/api/system` 核對實際指標。

## 安全與特權操作

- FastAPI 使用獨立的 `littlegateway` 帳號和單一程序。loopback TCP 的請求會比對 Linux 提供的對端連線及 UID，僅信任本機 root 所擁有的代理連線。裝置上的 root 屬於信任邊界。應用程式確認 HTTPS Host 和 Tailscale 使用者白名單，也獨立驗證 WebSocket Origin。
- 修改設定、診斷與控制端點需管理員、同源 Origin、JSON 內容和自訂 CSRF 標頭。稽核紀錄保存在 SQLite。應用沒有通用 Shell 或任意檔案存取端點。
- root 的唯讀收集器只輸出路由、DNS、出口節點偏好和固定來源的受限日誌。應用程式帳號本身沒有 journal 群組權限或 sudo 權限。初次安裝只啟用監控與唯讀收集器。
- 特權控制代理以 root 管理的 Unix socket 驗證呼叫程序 UID，只接受固定的 VPN 重啟與系統重開機。應用還要求單次、短效的確認權杖及對應文字。只有在設備有其他管理管道、獲核准且完成驗證之後，才設定 YAML 的 `controls_enabled: true`、以 root 建立 `/etc/littlegateway/enable-controls`、啟用 `littlegateway-control.socket` 並重啟儀表板。撤銷時刪除該標記，停用 socket 並停止控制服務。
- 服務綁定 `127.0.0.1`。發布腳本只新增未佔用的 Tailnet HTTPS 端點，並追蹤自己建立的精確代理設定。Funnel 身分沒有儀表板權限。

## API

透過登入後的 `/api/openapi.json` 查看 API schema。錯誤格式為 `{"error":{"code":"…","message":"…"}}`。

- 查詢 `GET /api/{status,system,network,tailscale,peers,routes,traffic,health,logs,settings,version}`
- 即時取樣 `WS /ws/metrics`
- 執行診斷 `POST /api/diagnostics`
- 儲存偏好 `POST /api/settings`
- 確認控制 `POST /api/control/{reboot,restart-vpn}/prepare`，再使用權杖和確認文字呼叫 `POST /api/control/{reboot,restart-vpn}`

## 判讀資料

- Tailscale 的本機宣告和控制平面核准是不同資料。儀表板以唯讀方式顯示本機宣告，並明確標示核准資料無法取得。專案未連接 Tailscale 控制平面 API。
- 流量以個別介面為單位，實體網卡和 Tailscale 介面的計數有交集。即時資料常駐記憶體，約每分鐘批次寫入 UTC 分鐘桶，查詢以可觀測秒數計算速率。主機突然斷電可能遺失最後一批樣本。日／月統計涵蓋保留期內實際取樣的流量。
- 校內監控使用設定檔中經授權的目標。ICMP 可達性與服務健康是兩種檢查。網管可另外使用應用層的服務監控。
- 電源資料來自 Raspberry Pi 韌體的電壓與降頻旗標。DHCP 目前支援可讀的 systemd-networkd 租約及 NetworkManager；其他 DHCP 用戶端可能顯示無法取得。
- 目前通知是站內健康警告。即時以外的診斷、DERP、系統及日誌資訊依背景採樣週期更新。近期系統日誌每個來源最多保留最近 100 條的唯讀檢視。
- 瀏覽器需使用帶有使用者身分的 Tailnet 裝置。Tailscale Serve 不為只有裝置標籤的來源提供使用者登入標頭。 [Tailscale 身分標頭](https://tailscale.com/docs/features/tailscale-serve#identity-headers)

## 解除安裝

```sh
sudo bash /opt/littlegateway/current/uninstall.sh
```

解除安裝會移除自己建立、且仍與所有權紀錄相符的 Serve 端點與 systemd 單元。保留部署設定、SQLite、安裝版本及備份，以便日後再安裝或離線取回資料。若 Serve 端點已被人工調整，解除安裝會停止並要求主機管理員檢視。既有 Tailscale 子網路路由、服務及外部 Serve 端點不受儀表板的服務管理影響。

MIT License 詳見 [LICENSE](LICENSE)。

## 網路測速

從側邊欄開啟 **網路測速**。測速需要管理員身分，Viewer 可讀取歷史和匯出 CSV。Quick、Standard、Extended 各方向預設為 5、10、20 秒，速度可切換 Mbps 和 MB/s。三個模式都使用手動觸發，整台閘道同時只執行一個工作。結果標示為目前部署位置的網路實測。

| 模式 | 測量路徑與方法 |
| --- | --- |
| Tailscale | 瀏覽器透過 Tailscale Serve HTTPS 下載串流及上傳隨機資料。支援原生 HTTP/2 或 HTTP/3 request stream 的瀏覽器使用單一上傳串流，其他瀏覽器使用最多四條有界的 HTTP 區塊請求。下載以瀏覽器收到的位元組計算，上傳以閘道接收的位元組計算。結果包含瀏覽器、TLS、代理、VPN 及兩側處理成本。 |
| Internet | Pi 以有界 HTTPS 傳輸測試對外效能，預設使用 Cloudflare 公開測速端點。自動模式比較已設定且可用端點的 RTT，也可手動選擇。使用版本鎖定的開源 HTTPX 串流介面直接執行，以控制每方向的資料預算和時間。開源 HTTP 測量模式無需安裝或接受專有測速 CLI 的授權。 [Cloudflare 測速實作](https://github.com/cloudflare/speedtest) |
| LAN | 非 root 程序以 iperf3 對 YAML 白名單內的單一 IP 執行 TCP 或 UDP 雙方向測試，支援每方向 3–20 秒與最多四條平行串流。系統提供 iperf3，且管理員設定具授權的測速主機後才可執行。 [Debian 12 iperf3 手冊](https://manpages.debian.org/bookworm/iperf3/iperf3.1.en.html) |

Tailscale 與 Internet 的閒置及負載延遲使用各階段應用層 RTT 的中位數，抖動使用相鄰閒置 RTT 絕對差的平均。峰值取自實際傳輸速率樣本。Tailscale Direct 或 DERP 只有近期節點快取能可靠比對實際來源時才會填入。LAN 的 UDP 抖動與遺失率取雙方向接收統計中較高的值。Internet HTTPS 模式無法可靠推導封包遺失率。LAN 使用 Debian 12 的 iperf3 JSON 摘要，測試進度呈現目前階段，方向結束後才會取得該方向的每秒樣本。

`speedtest` 設定支援每方向最高流量、最高速率、單獨的 UDP 速率上限及冷卻時間。表單可下調此次測試的流量上限。Internet 自訂伺服器必須是可信任的公開 HTTPS 端點，並相容 `/__down?bytes=N` 與 `POST /__up`。瀏覽器與 Internet 方向以應用層位元組限制流量，LAN 以 iperf3 的分流速率和時間限制流量。傳輸需要持續的 WebSocket 控制連線，斷線、取消或逾時會結束工作。歷史沿用 SQLite 保留天數，CSV 至多匯出最近 5,000 筆符合模式的資料。

測速 API 包含 `GET /api/speedtest/capabilities`、`POST /api/speedtest/start`、`GET /api/speedtest/{id}`、`POST /api/speedtest/{id}/cancel`、`GET /api/speedtest/history` 及 `GET /api/speedtest/history.csv`。使用 `WS /ws/speedtest/{id}` 追蹤工作。瀏覽器傳輸使用同一工作專用的短效權杖。

本機瀏覽器驗收可在測試 YAML 將 `speedtest.max_mib_per_direction` 設為 4、`cooldown_seconds` 設為 10，並用新的測試 SQLite 資料庫啟動開發模式。Speed Test 瀏覽器測試會產生實際回環流量。
