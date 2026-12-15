"""Questions with 不再詢問: each yes / no question the program asks has a key; ticking 不再詢問
remembers the answer given then (QSettings ask/<key>: "yes" or "no") and the question is not
asked again. 設定 > 詢問 resets them all or sets each (每次詢問 / 一律「是」 / 一律「否」).
Notices (NOTICES) are told, not asked: ticking 不再提醒 stops one (ask/notice_<key>: "off"); 設定 > 詢問 turns each on or off.
Questions whose wrong remembered answer would lose work for good (unsaved changes, deleting
for ever) are not here: they are always asked."""
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QCheckBox, QMessageBox
from ..i18n import N_, tr

SETTINGS = ("KiaseCut", "KiaseCut")              # (MainWindow.SETTINGS)
QUESTIONS = {                                    # key: what it asks, as the settings list it
    "delete_timeline": N_("刪除時間線（和上面的片段）"),
    "overwrite_project": N_("另存新檔時覆蓋同名的專案檔"),
    "collect_media": N_("把專案資料夾外的素材複製進 Media"),
    "delete_compound": N_("刪除複合片段（和使用它的片段）"),
    "delete_vfx_node": N_("刪除 VFX Node（使用它的片段保留各自的副本）"),
    "delete_vfx_folder": N_("刪除 VFX Node 的資料夾（裡面的項目移到上一層）"),
    "unmake_component": N_("轉回複合片段時清掉片段自己設定的參數"),
    "delete_param": N_("刪除元件參數時清掉片段自己設定的值"),
    "delete_tracks": N_("刪除有片段的軌道"),
    "delete_media": N_("刪除專案素材（移到資源回收筒）"),
    "remove_media": N_("移除專案素材（只移除連結，檔案留在原處）"),
    "clear_cache": N_("清除專案緩存"),
    "delete_library": N_("刪除 Library 的項目（移到資源回收筒）"),
    "overwrite_layout": N_("另存新佈局時覆寫同名的佈局"),
    "delete_layout": N_("刪除佈局"),
    "delete_project": N_("專案管理器：把專案或資料夾移到資源回收筒"),
    "remove_thumbnail": N_("專案管理器：拿掉由 _thumbnail 畫的縮圖"),
    "reset_bpm": N_("重置 BPM 對齊"),
    "speed_keys": N_("變速曲線：換掉方式時清掉它的點"),
    "variable_kind": N_("文字變數：換類型時清掉它的關鍵幀"),
    "paste_svg": N_("貼上 SVG：「是」貼成向量圖、「否」貼成純文字（Ctrl+Shift+V 貼另一種）"),
    "delete_rack": N_("刪除還有片段在用的全局參數"),
    "kdesign_keep_layers": N_("KiaseDesign 刪掉的圖層在這裡有改動：「是」保留、「否」一起刪掉"),
}
NOTICES = {                                      # key: what it tells, as the settings list it
    "background_download": N_("在背景下載時，告訴我去哪裡看進度"),
}
ANSWERS = (("", N_("每次詢問")), ("yes", N_("一律「是」")), ("no", N_("一律「否」")))


def remembered(key):
    """"yes", "no" or "" (ask)."""
    v = QSettings(*SETTINGS).value("ask/" + key, "")
    return v if v in ("yes", "no") else ""


def remember(key, answer):
    s = QSettings(*SETTINGS)
    if answer in ("yes", "no"):
        s.setValue("ask/" + key, answer)
    else:
        s.remove("ask/" + key)


def reset():
    """Ask every question again."""
    s = QSettings(*SETTINGS)
    s.remove("ask")


def question(parent, key, title, text):
    """Yes (True) or no, asked unless 不再詢問 was ticked for key before."""
    v = remembered(key)
    if v:
        return v == "yes"
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Yes | QMessageBox.No, parent)
    box.setDefaultButton(QMessageBox.Yes)
    again = QCheckBox(tr("不再詢問"))
    box.setCheckBox(again)
    yes = box.exec() == QMessageBox.Yes
    if again.isChecked():
        remember(key, "yes" if yes else "no")
    return yes


def notice_on(key):
    return QSettings(*SETTINGS).value("ask/notice_" + key, "") != "off"


def set_notice(key, on):
    s = QSettings(*SETTINGS)
    if on:
        s.remove("ask/notice_" + key)
    else:
        s.setValue("ask/notice_" + key, "off")


def notice(parent, key, title, text):
    """Tell text, unless 不再提醒 was ticked for key before."""
    if not notice_on(key):
        return
    box = QMessageBox(QMessageBox.Information, title, text, QMessageBox.Ok, parent)
    again = QCheckBox(tr("不再提醒"))
    box.setCheckBox(again)
    box.exec()
    if again.isChecked():
        set_notice(key, False)
