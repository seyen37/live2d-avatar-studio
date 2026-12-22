# live2d-avatar-studio

teacher04 角色的**免 Cubism SDK 網頁版**：把 54 層拆件轉成 [LangCore Live2D Studio](https://github.com/Misakago/langcore-live2d-studio) 的角色包，在瀏覽器裡轉頭、眨眼、對嘴、做手勢，也能開鏡頭面捕。

> 狀態：本機可試玩。角色圖沒有放進這個 repo，也還沒有公開網址。

## 怎麼跑

需要 Git、Node.js 22 以上、pnpm，以及 Python 3（`pip install opencv-python-headless numpy`）。

```bash
# 1. 54 層透明 PNG（3504x4672）＋母圖 → pack/teacher04/
python tools/build_pack.py --layers <layers 資料夾> --master <母圖.png>

# 2. 抓固定版本的上游工作台、拿掉它的角色、裝上我們的角色包並建置
node tools/setup.mjs --build
```

完成後雙擊 `studio/dist/start.bat`（Mac 用 `start.command`）。開發時改用 `cd studio && pnpm run dev`。

## 檔案

| 位置 | 內容 |
|---|---|
| `tools/build_pack.py` | 併層、清殘線、裁切，輸出 37 個部件和 `rig.json` |
| `tools/setup.mjs` | 取得上游 `e259b28`（v2.0.0）並換上角色包 |
| `character/` | 角色設定：支點、表情與手勢、授權 |
| `play/` | 本機用的小型伺服器 |
| `pack/`、`studio/` | 腳本產物，已列入 `.gitignore` |

## 來源

工作台程式碼由 `setup.mjs` 直接取自上游固定版本，本 repo 不複製也不修改。上游內附的角色素材（CC BY-NC-ND 4.0）會在建置前移除。做法另參考 [Colorzuiko/Live2D](https://github.com/Colorzuiko/Live2D)。

姊妹專案：[live2d-avatar](https://github.com/seyen37/live2d-avatar)（官方 Cubism 格式版）。

## 授權
- 程式碼：AGPL-3.0（沿用上游，見 [LICENSE](LICENSE)）
- 角色圖層：版權屬於 seyen37，保留所有權利（見 [character/LICENSE.md](character/LICENSE.md)）
