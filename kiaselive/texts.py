"""The English of the texts only KiaseLive has (KiaseCut's own are in kiasecut/i18n_en*.py)."""
from kiasecut import i18n

EN = {
    "匯入場景…": "Import scene…",
    "匯出場景…": "Export scene…",
    "在 OBS 顯示編輯畫面": "Show editing in OBS",
    "OBS 來不及時的預覽": "Preview when OBS falls behind",
    "直播或錄影時": "While streaming or recording",
    "沒有直播或錄影時": "While neither streaming nor recording",
    "每秒 4 格": "4 frames per second",
    "每秒 8 格": "8 frames per second",
    "每秒 15 格": "15 frames per second",
    "每秒 30 格": "30 frames per second",
    "約 75%": "About 75%",
    "不少畫": "Not reduced",
    "匯入場景": "Import scene",
    "匯出場景": "Export scene",
    "undo|匯入場景": "Import scene",
    "新增時間": "Add time",
    "時間：加一個會自己走的時間（系統時間、持續時間）": "Time: add a time that runs by itself (system time, elapsed time)",
    "undo|新增時間": "Add time",
    "新增 OBS 物件": "Add OBS object",
    "undo|新增 OBS 物件": "Add OBS object",
    "OBS 物件：把 OBS 的來源（鏡頭、遊戲、視窗…）放進場景": "OBS object: put one of OBS's sources (camera, game, window…) into the scene",
    "OBS 場景": "OBS scene",
    "OBS 裡還沒有來源": "OBS has no sources yet",
    "沒有連上 OBS：請從 OBS 裡 KiaseLive 來源的「編輯」打開": "Not connected to OBS: open this from “Edit” on a KiaseLive source in OBS",
    "KiaseLive 場景 (*.klive)": "KiaseLive scene (*.klive)",
    "先打開要匯出的場景": "Open the scene to export first",
    "已匯出場景「{name}」": "Exported the scene “{name}”",
    "已匯入場景「{name}」": "Imported the scene “{name}”",
    "這些檔案找不到，沒有放進去：\n": "These files could not be found and were left out:\n",
    "不是 KiaseLive 場景檔": "Not a KiaseLive scene file",
    "這個場景檔需要較新版本的 KiaseLive": "This scene file needs a newer KiaseLive",
    "磁碟空間不夠：這個場景的檔案要 {size}": "Not enough disk space: this scene's files need {size}",
    "場景檔壞了": "The scene file is damaged",
    "存檔（Ctrl+S）之後 OBS 才會更新": "OBS is updated once you save (Ctrl+S)",
}


def add():
    """They are looked up as KiaseCut's are (after the language was set)."""
    if i18n.language() == "en":
        i18n._catalog.update(EN)
