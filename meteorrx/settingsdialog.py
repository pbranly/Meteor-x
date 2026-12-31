"""All parameters window: every setting of the configuration file (meteorx.ini) in one table, with its default value
and the description written in the file, a filter, drop-down lists for the known choices and a check before saving."""
from __future__ import annotations

import os
import re

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QStyledItemDelegate,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import config

TEXTS = {
    "en": dict(menu="Settings", action="All parameters…", title="All parameters", param="Parameter", value="Value",
               default="Default", filter="Filter (name, value, description)…", only_mod="Only values changed from the default",
               reset="Default value", save="Save", close="Close", open_file="Open the .ini file",
               note="Receiver settings apply at the next reception; language and some displays at the next start.",
               invalid="Invalid values (not saved):", saved="{n} parameter(s) saved", nodesc="(no description)",
               modified="changed", none="(none)"),
    "fr": dict(menu="Paramètres", action="Tous les paramètres…", title="Tous les paramètres", param="Paramètre",
               value="Valeur", default="Défaut", filter="Filtrer (nom, valeur, description)…",
               only_mod="Seulement les valeurs modifiées par rapport au défaut", reset="Valeur par défaut",
               save="Enregistrer", close="Fermer", open_file="Ouvrir le fichier .ini",
               note="Les réglages du récepteur s'appliquent à la prochaine réception ; la langue et certains affichages au prochain démarrage.",
               invalid="Valeurs invalides (non enregistrées) :", saved="{n} paramètre(s) enregistré(s)",
               nodesc="(pas de description)", modified="modifié", none="(aucun)"),
    "it": dict(menu="Impostazioni", action="Tutti i parametri…", title="Tutti i parametri", param="Parametro",
               value="Valore", default="Predefinito", filter="Filtra (nome, valore, descrizione)…",
               only_mod="Solo i valori modificati rispetto al predefinito", reset="Valore predefinito",
               save="Salva", close="Chiudi", open_file="Apri il file .ini",
               note="Le impostazioni del ricevitore si applicano alla prossima ricezione; lingua e alcune schermate al prossimo avvio.",
               invalid="Valori non validi (non salvati):", saved="{n} parametro/i salvato/i", nodesc="(nessuna descrizione)",
               modified="modificato", none="(nessuno)"),
    "es": dict(menu="Ajustes", action="Todos los parámetros…", title="Todos los parámetros", param="Parámetro",
               value="Valor", default="Predeterminado", filter="Filtrar (nombre, valor, descripción)…",
               only_mod="Solo los valores cambiados respecto al predeterminado", reset="Valor predeterminado",
               save="Guardar", close="Cerrar", open_file="Abrir el archivo .ini",
               note="Los ajustes del receptor se aplican en la próxima recepción; el idioma y algunas pantallas al reiniciar.",
               invalid="Valores no válidos (no guardados):", saved="{n} parámetro(s) guardado(s)",
               nodesc="(sin descripción)", modified="modificado", none="(ninguno)"),
    "de": dict(menu="Einstellungen", action="Alle Parameter…", title="Alle Parameter", param="Parameter", value="Wert",
               default="Standard", filter="Filtern (Name, Wert, Beschreibung)…",
               only_mod="Nur gegenüber dem Standard geänderte Werte", reset="Standardwert", save="Speichern",
               close="Schließen", open_file=".ini-Datei öffnen",
               note="Empfängereinstellungen gelten ab dem nächsten Empfang; Sprache und manche Anzeigen nach dem Neustart.",
               invalid="Ungültige Werte (nicht gespeichert):", saved="{n} Parameter gespeichert",
               nodesc="(keine Beschreibung)", modified="geändert", none="(keine)"),
    "pt": dict(menu="Definições", action="Todos os parâmetros…", title="Todos os parâmetros", param="Parâmetro",
               value="Valor", default="Predefinição", filter="Filtrar (nome, valor, descrição)…",
               only_mod="Só os valores alterados face à predefinição", reset="Valor predefinido", save="Guardar",
               close="Fechar", open_file="Abrir o ficheiro .ini",
               note="As definições do recetor aplicam-se na próxima receção; o idioma e alguns ecrãs no próximo arranque.",
               invalid="Valores inválidos (não guardados):", saved="{n} parâmetro(s) guardado(s)",
               nodesc="(sem descrição)", modified="alterado", none="(nenhum)"),
}
BOOLS = {"yes", "no", "true", "false", "on", "off"}
SKIP_SECTIONS = {"satellites"}            # the satellite list has its own format


def texts(lang: str) -> dict:
    return TEXTS.get(lang, TEXTS["en"])


def parse_defaults() -> dict:
    """{(section, key): dict(default, desc, options)} from the default file: the comment lines right above a key
    are its description; a comment like  '; key = a | b | c'  lists its choices."""
    out, sec, buf = {}, None, []
    for raw in config.DEFAULT_INI.splitlines():
        ln = raw.strip()
        if not ln:
            buf = []
        elif ln.startswith(";"):
            buf.append(ln.lstrip("; ").rstrip())
        elif ln.startswith("[") and ln.endswith("]"):
            sec, buf = ln[1:-1], []
        elif "=" in ln and sec:
            key, _, val = ln.partition("=")
            key = key.strip()
            options = []
            for c in buf:
                m = re.match(rf"^{re.escape(key)}\s*=\s*(.+)$", c)
                if m and "|" in m.group(1):
                    options = [o.strip() for o in m.group(1).split("|") if o.strip()]
            out[(sec, key)] = dict(default=val.strip(), options=options,
                                   desc="\n".join(c for c in buf if c and not re.match(r"^[-=~ ]{4,}", c)))
            buf = []
    return out


class _ValueDelegate(QStyledItemDelegate):
    """Drop-down list for yes/no values and for settings with a known list of choices."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dlg = dialog

    def createEditor(self, parent, option, index):
        if index.column() != 2:
            return None
        info = self.dlg.row_info[index.row()]
        choices = info["options"] or (["yes", "no"] if info["default"].lower() in BOOLS else [])
        if not choices:
            return super().createEditor(parent, option, index)
        box = QComboBox(parent)
        box.setEditable(bool(info["options"]))
        box.addItems(choices)
        return box

    def setEditorData(self, editor, index):
        if isinstance(editor, QComboBox):
            editor.setCurrentText(index.data(Qt.DisplayRole) or "")
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentText().strip(), Qt.DisplayRole)
        else:
            super().setModelData(editor, model, index)


class SettingsDialog(QDialog):
    def __init__(self, cfg, lang: str, parent=None):
        super().__init__(parent)
        self.cfg, self.tx = cfg, texts(lang)
        self.changed: dict = {}                       # (section, key) -> new value, once saved
        self.setWindowTitle(self.tx["title"])
        self.resize(980, 640)
        defaults = parse_defaults()
        self.row_info: list[dict] = []
        rows = []
        seen = set()
        for sec in cfg.raw.sections():
            if sec in SKIP_SECTIONS:
                continue
            for key in cfg.raw.options(sec):
                seen.add((sec, key))
                rows.append((sec, key))
        for sk in defaults:                           # settings the file does not mention yet
            if sk not in seen and sk[0] not in SKIP_SECTIONS:
                rows.append(sk)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(self.tx["filter"])
        self.filter.setClearButtonEnabled(True)
        self.only_mod = QCheckBox(self.tx["only_mod"])
        top.addWidget(self.filter, 1)
        top.addWidget(self.only_mod)
        lay.addLayout(top)

        self.table = QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels([self.tx["param"], self.tx["default"], self.tx["value"]])
        # column order on screen: Parameter | Default | Value (value = the one that is edited, nearest to the buttons)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed |
                                   QAbstractItemView.AnyKeyPressed)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 200)
        self.table.setItemDelegate(_ValueDelegate(self))
        self.table.blockSignals(True)
        bold = QFont()
        bold.setBold(True)
        for r, (sec, key) in enumerate(rows):
            d = defaults.get((sec, key), {})
            cur = cfg.raw.get(sec, key, raw=True, fallback=None) if cfg.raw.has_option(sec, key) else d.get("default", "")
            info = dict(sec=sec, key=key, default=d.get("default", ""), has_default=(sec, key) in defaults,
                        desc=d.get("desc", ""), options=d.get("options", []), start=cur)
            self.row_info.append(info)
            name = QTableWidgetItem(f"{sec}.{key}")
            name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            dflt = QTableWidgetItem(info["default"] if info["has_default"] else "—")
            dflt.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            dflt.setForeground(QBrush(QColor("#7f968c")))
            val = QTableWidgetItem(cur)
            self.table.setItem(r, 0, name)
            self.table.setItem(r, 1, dflt)
            self.table.setItem(r, 2, val)
        self.table.blockSignals(False)
        self._bold = bold
        lay.addWidget(self.table, 1)

        self.desc = QPlainTextEdit()
        self.desc.setReadOnly(True)
        self.desc.setMaximumHeight(118)
        lay.addWidget(self.desc)

        note = QLabel(self.tx["note"])
        note.setWordWrap(True)
        lay.addWidget(note)
        path = QLabel(cfg.path)
        path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(path)

        btns = QHBoxLayout()
        self.b_open = QPushButton(self.tx["open_file"])
        self.b_reset = QPushButton(self.tx["reset"])
        self.b_save = QPushButton(self.tx["save"])
        self.b_close = QPushButton(self.tx["close"])
        self.b_save.setDefault(True)
        for b in (self.b_open, self.b_reset):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(self.b_save)
        btns.addWidget(self.b_close)
        lay.addLayout(btns)

        self.filter.textChanged.connect(self._apply_filter)
        self.only_mod.toggled.connect(self._apply_filter)
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._show_desc)
        self.b_reset.clicked.connect(self._reset_selected)
        self.b_save.clicked.connect(self._save)
        self.b_close.clicked.connect(self.reject)
        self.b_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(cfg.path)))
        for r in range(len(rows)):
            self._style_row(r)
        if rows:
            self.table.selectRow(0)

    # ------------------------------------------------------------------ helpers
    def _value(self, r: int) -> str:
        return (self.table.item(r, 2).text() or "").strip()

    def _is_edited(self, r: int) -> bool:
        return self._value(r) != (self.row_info[r]["start"] or "").strip()

    def _differs_from_default(self, r: int) -> bool:
        i = self.row_info[r]
        return i["has_default"] and self._value(r) != i["default"].strip()

    def _style_row(self, r: int):
        edited, nondefault = self._is_edited(r), self._differs_from_default(r)
        for c in (0, 2):
            it = self.table.item(r, c)
            it.setFont(self._bold if edited else QFont())
        self.table.item(r, 2).setBackground(QBrush(QColor(60, 90, 50, 110)) if edited else
                                            (QBrush(QColor(60, 70, 40, 60)) if nondefault else QBrush()))

    def _item_changed(self, item):
        if item.column() == 2:
            self._style_row(item.row())
            self._apply_filter()

    def _apply_filter(self, *_):
        q = self.filter.text().strip().lower()
        only = self.only_mod.isChecked()
        for r, i in enumerate(self.row_info):
            hay = f"{i['sec']}.{i['key']} {self._value(r)} {i['default']} {i['desc']}".lower()
            hide = (q and q not in hay) or (only and not (self._is_edited(r) or self._differs_from_default(r)))
            self.table.setRowHidden(r, bool(hide))

    def _show_desc(self):
        rows = sorted({ix.row() for ix in self.table.selectedIndexes()})
        if not rows:
            return
        i = self.row_info[rows[0]]
        head = f"[{i['sec']}]  {i['key']}"
        if i["has_default"]:
            head += f"    ({self.tx['default']}: {i['default'] or self.tx['none']})"
        if i["options"]:
            head += "    " + " | ".join(i["options"])
        self.desc.setPlainText(head + "\n\n" + (i["desc"] or self.tx["nodesc"]))

    def _reset_selected(self):
        self.table.blockSignals(True)
        for r in sorted({ix.row() for ix in self.table.selectedIndexes()}):
            i = self.row_info[r]
            if i["has_default"]:
                self.table.item(r, 2).setText(i["default"])
                self._style_row(r)
        self.table.blockSignals(False)
        self._apply_filter()

    # ------------------------------------------------------------------ check and save
    @staticmethod
    def _problem(info: dict, value: str) -> str:
        d = info["default"].strip()
        if not info["has_default"] or value == "":
            return ""
        low = value.lower()
        if d.lower() in BOOLS:
            return "" if low in BOOLS | {"1", "0"} else "yes / no"
        if info["options"] and low not in [o.lower() for o in info["options"]]:
            return " | ".join(info["options"])
        try:
            if re.fullmatch(r"[-+]?\d+", d):
                int(value)
            elif re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?", d):
                float(value)
        except ValueError:
            return "number"
        return ""

    def _save(self):
        bad, edits = [], {}
        for r, i in enumerate(self.row_info):
            if not self._is_edited(r):
                continue
            value = self._value(r)
            why = self._problem(i, value)
            if why:
                bad.append(f"  {i['sec']}.{i['key']} = {value!r}   ({why})")
            else:
                edits[(i["sec"], i["key"])] = value
        if bad:
            QMessageBox.warning(self, self.tx["title"], self.tx["invalid"] + "\n\n" + "\n".join(bad))
            return
        for (sec, key), value in edits.items():
            self.cfg.set(sec, key, value)
        self.changed = edits
        self.accept()
