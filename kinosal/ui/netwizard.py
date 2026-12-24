"""Přidání zdrojů ze sítě: najít server → přihlásit (uložené údaje) → označit víc složek najednou."""
import uuid

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QProgressBar, QPushButton, QStackedWidget, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from ..player_extras import run_bg


def _key(host):
    return (host or "").strip().upper()


def saved_login(settings, *hosts):
    logins = settings.get("smb_logins") or {}
    for h in hosts:
        if h and _key(h) in logins:
            return logins[_key(h)]
    return None


def save_login(settings, hosts, user, password, domain):
    logins = dict(settings.get("smb_logins") or {})
    for h in hosts:
        if h:
            logins[_key(h)] = {"username": user, "password": password, "domain": domain}
    settings["smb_logins"] = logins
    settings.save()


class NetworkWizard(QDialog):
    """Výsledek: self.result_sources = [cfg zdroje, …]."""

    def __init__(self, settings, parent=None, host=None, pick_folder=False):
        super().__init__(parent)
        self.settings = settings
        self.pick = pick_folder         # výběr jedné složky (databáze sledování) místo přidání zdrojů
        self.result_sources = []
        self.server = None              # {"ip", "name"}
        self.setWindowTitle("Složka pro databázi sledování" if pick_folder else "Přidat zdroje ze sítě")
        self.resize(640, 560)
        v = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setStyleSheet("font-size: 15pt; font-weight: 700;")
        v.addWidget(self.head)
        self.sub = QLabel()
        self.sub.setProperty("role", "muted")
        self.sub.setWordWrap(True)
        v.addWidget(self.sub)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)

        # --- 1) servery
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        l1.setContentsMargins(0, 6, 0, 0)
        self.prog = QProgressBar()
        self.prog.setRange(0, 0)
        self.prog.setMaximumHeight(6)
        self.prog.setTextVisible(False)
        l1.addWidget(self.prog)
        self.servers = QListWidget()
        self.servers.setObjectName("Panel")
        self.servers.itemDoubleClicked.connect(lambda it: self._pick_server(it.data(Qt.ItemDataRole.UserRole)))
        l1.addWidget(self.servers, 1)
        h = QHBoxLayout()
        self.manual = QLineEdit()
        self.manual.setPlaceholderText("nebo zadejte adresu serveru: 192.168.1.10 / nas.local")
        self.manual.returnPressed.connect(self._manual)
        h.addWidget(self.manual, 1)
        b = QPushButton("Pokračovat")
        b.clicked.connect(self._manual)
        h.addWidget(b)
        l1.addLayout(h)
        h = QHBoxLayout()
        self.b_rescan = QPushButton("⟳  Hledat znovu")
        self.b_rescan.clicked.connect(self._discover)
        h.addWidget(self.b_rescan)
        h.addStretch()
        b_next = QPushButton("Vybrat server")
        b_next.setObjectName("primary")
        b_next.clicked.connect(lambda: self.servers.currentItem() and
                               self._pick_server(self.servers.currentItem().data(Qt.ItemDataRole.UserRole)))
        h.addWidget(b_next)
        l1.addLayout(h)
        self.stack.addWidget(p1)

        # --- 2) přihlášení
        p2 = QWidget()
        l2 = QVBoxLayout(p2)
        f = QFormLayout()
        self.guest = QCheckBox("Přihlásit jako host (bez jména a hesla)")
        self.guest.toggled.connect(self._guest)
        self.user = QLineEdit()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw.returnPressed.connect(self._login)
        self.domain = QLineEdit()
        self.domain.setPlaceholderText("většinou nepovinné")
        self.remember = QCheckBox("Uložit přihlašovací údaje pro tento server")
        self.remember.setChecked(True)
        f.addRow("", self.guest)
        f.addRow("Uživatel:", self.user)
        f.addRow("Heslo:", self.pw)
        f.addRow("Doména:", self.domain)
        f.addRow("", self.remember)
        l2.addLayout(f)
        self.login_err = QLabel()
        self.login_err.setWordWrap(True)
        self.login_err.setStyleSheet("color: #ef4444;")
        l2.addWidget(self.login_err)
        l2.addStretch()
        h = QHBoxLayout()
        b = QPushButton("‹  Zpět")
        b.clicked.connect(lambda: self._page(0))
        h.addWidget(b)
        h.addStretch()
        self.b_login = QPushButton("Připojit")
        self.b_login.setObjectName("primary")
        self.b_login.clicked.connect(self._login)
        h.addWidget(self.b_login)
        l2.addLayout(h)
        self.stack.addWidget(p2)

        # --- 3) sdílení a složky (víc najednou)
        p3 = QWidget()
        l3 = QVBoxLayout(p3)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemChanged.connect(lambda *_: self._count())
        self.tree.currentItemChanged.connect(lambda *_: self._count())
        l3.addWidget(self.tree, 1)
        h = QHBoxLayout()
        h.addWidget(QLabel("Sdílení, které není v seznamu:"))
        self.share_manual = QLineEdit()
        self.share_manual.setPlaceholderText("název sdílení")
        h.addWidget(self.share_manual, 1)
        b = QPushButton("Přidat do seznamu")
        b.clicked.connect(lambda: self._add_share(self.share_manual.text().strip()))
        h.addWidget(b)
        l3.addLayout(h)
        h = QHBoxLayout()
        b = QPushButton("‹  Zpět")
        b.clicked.connect(lambda: self._page(1))
        h.addWidget(b)
        h.addStretch()
        self.b_add = QPushButton("Přidat označené")
        self.b_add.setObjectName("primary")
        self.b_add.clicked.connect(self._finish)
        h.addWidget(self.b_add)
        l3.addLayout(h)
        self.stack.addWidget(p3)

        if host:
            self._pick_server({"ip": host, "name": host})
        else:
            self._page(0)
            self._discover()

    # ------------------------------------------------------------ stránky
    def _page(self, i):
        self.stack.setCurrentIndex(i)
        name = (self.server or {}).get("name") or ""
        self.head.setText(["Servery v síti", f"Přihlášení – {name}", f"Složky na {name}"][i])
        self.sub.setText([
            "Hledám počítače a NAS se sdílenými složkami (Samba / Windows sdílení) ve vaší síti…",
            "Údaje se uloží a příště se doplní samy (u všech zdrojů na tomto serveru).",
            "Klepněte na složku (nebo celé sdílení), kde bude databáze. Na ostatních zařízeních vyberte stejnou. "
            "Rozbalením šipkou se dostanete do podsložek." if self.pick else
            "Zaškrtněte jednu nebo víc složek (i celá sdílení). Rozbalením šipkou se dostanete do podsložek. "
            "Každá označená složka se přidá jako samostatný zdroj."][i])

    # ------------------------------------------------------------ 1) hledání
    def _discover(self):
        from .. import netfind
        self.servers.clear()
        self.prog.show()
        self.b_rescan.setEnabled(False)
        run_bg(netfind.discover, self._found)

    def _found(self, res, err):
        self.prog.hide()
        self.b_rescan.setEnabled(True)
        self.servers.clear()
        for s in res or []:
            label = s["name"] if s["name"] == s["ip"] else f"{s['name']}   ·   {s['ip']}"
            if s.get("self"):
                label += "   (tento počítač)"
            if saved_login(self.settings, s["name"], s["ip"]):
                label += "   🔑"
            it = QListWidgetItem("🖧   " + label)
            it.setData(Qt.ItemDataRole.UserRole, s)
            self.servers.addItem(it)
        if not res:
            self.sub.setText("Žádný server nenalezen" + (f" ({err})" if err else "") +
                             ". Zadejte adresu ručně dole, nebo zkuste Hledat znovu.")
        else:
            self.sub.setText(f"Nalezeno {len(res)} – vyberte server (🔑 = uložené přihlášení).")
            self.servers.setCurrentRow(0)

    def _manual(self):
        h = self.manual.text().strip().strip("\\/")
        if h.lower().startswith("smb://"):
            h = h[6:]
        h = h.split("/")[0].split("\\")[0]
        if h:
            self._pick_server({"ip": h, "name": h})

    def _pick_server(self, s):
        if not s:
            return
        self.server = s
        lg = saved_login(self.settings, s.get("name"), s.get("ip"))
        if lg is None:
            # stejný server už jako zdroj? převzít jeho přihlášení
            for src in self.settings.sources():
                if src.get("type") == "smb" and _key(src.get("host")) in (_key(s.get("ip")), _key(s.get("name"))):
                    lg = {"username": src.get("username", ""), "password": src.get("password", ""),
                          "domain": src.get("domain", "")}
                    break
        lg = lg or {}
        self.user.setText(lg.get("username", ""))
        self.pw.setText(lg.get("password", ""))
        self.domain.setText(lg.get("domain", ""))
        self.guest.setChecked(bool(lg) and not lg.get("username"))
        self.login_err.clear()
        self._page(1)
        if lg:                       # uložené údaje → rovnou připojit
            self._login()

    def _guest(self, on):
        for w in (self.user, self.pw, self.domain):
            w.setEnabled(not on)

    # ------------------------------------------------------------ 2) přihlášení
    def _creds(self):
        if self.guest.isChecked():
            return "", "", ""
        return self.user.text().strip(), self.pw.text(), self.domain.text().strip()

    def _login(self):
        from .. import netfind
        u, p, d = self._creds()
        host = self.server["ip"]
        self.b_login.setEnabled(False)
        self.login_err.setText("Připojuji…")
        run_bg(lambda: netfind.list_shares(host, u, p, d), self._shares)

    def _shares(self, res, err):
        self.b_login.setEnabled(True)
        if err and isinstance(err, PermissionError):
            self.login_err.setText(str(err))
            return
        self.login_err.clear()
        u, p, d = self._creds()
        if self.remember.isChecked():
            save_login(self.settings, [self.server.get("name"), self.server.get("ip")], u, p, d)
        self.tree.clear()
        for name in res or []:
            self._add_share(name)
        self._page(2)
        if err:
            self.sub.setText(str(err))
        self._count()

    # ------------------------------------------------------------ 3) složky
    def _node(self, parent, text, share, path):
        it = QTreeWidgetItem([("🗂  " if not path else "📁  ") + text])
        it.setData(0, Qt.ItemDataRole.UserRole, (share, path))
        if not self.pick:
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Unchecked)
        it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        (parent.addChild(it) if parent is not None else self.tree.addTopLevelItem(it))
        return it

    def _add_share(self, name):
        if not name:
            return
        for i in range(self.tree.topLevelItemCount()):
            if self.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)[0].lower() == name.lower():
                return
        self._node(None, name, name, "")
        self.share_manual.clear()

    def _cfg(self, share, path):
        u, p, d = self._creds()
        s = self.server
        nm = s.get("name") or s["ip"]
        label = f"{nm}/{share}" + (f"/{path.rsplit('/', 1)[-1]}" if path else "")
        return {"id": uuid.uuid4().hex[:8], "type": "smb", "name": label, "host": s["ip"], "server_name": nm,
                "share": share, "path": path, "username": u, "password": p, "domain": d, "port": 445}

    def _expand(self, it):
        if it.data(0, Qt.ItemDataRole.UserRole + 1):      # už načteno
            return
        it.setData(0, Qt.ItemDataRole.UserRole + 1, True)
        share, path = it.data(0, Qt.ItemDataRole.UserRole)
        from ..sources import make_source
        cfg = self._cfg(share, "")
        loading = QTreeWidgetItem(["Načítám…"])
        it.addChild(loading)

        def done(res, err):
            it.removeChild(loading)
            if err:
                e = QTreeWidgetItem([f"Chyba: {err}"])
                it.addChild(e)
                return
            dirs = sorted((n for n, is_dir, *_ in res if is_dir and not n.startswith(".")), key=str.lower)
            for n in dirs:
                self._node(it, n, share, f"{path}/{n}".strip("/"))
            if not dirs:
                it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
        run_bg(lambda: make_source(cfg).list_dir(path), done)

    def _checked(self):
        out = []

        def walk(it):
            if it.checkState(0) == Qt.CheckState.Checked and it.data(0, Qt.ItemDataRole.UserRole):
                out.append(it.data(0, Qt.ItemDataRole.UserRole))
            for i in range(it.childCount()):
                walk(it.child(i))
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return out

    def _count(self):
        if self.pick:
            cur = self.tree.currentItem()
            ok = bool(cur and cur.data(0, Qt.ItemDataRole.UserRole))
            self.b_add.setText("Použít vybranou složku")
            self.b_add.setEnabled(ok)
            return
        n = len(self._checked())
        self.b_add.setText(f"Přidat označené ({n})" if n else "Přidat označené")
        self.b_add.setEnabled(n > 0)

    def _finish(self):
        if self.pick:
            share, path = self.tree.currentItem().data(0, Qt.ItemDataRole.UserRole)
            cfg = self._cfg(share, path)
            for k in ("id", "name", "type"):
                cfg.pop(k, None)
            self.result_sources = [cfg]
            self.accept()
            return
        existing = {(s.get("host", "").upper(), s.get("share", "").lower(), (s.get("path") or "").strip("/").lower())
                    for s in self.settings.sources() if s.get("type") == "smb"}
        out = []
        for share, path in self._checked():
            if (self.server["ip"].upper(), share.lower(), path.lower()) in existing:
                continue                      # už existuje
            out.append(self._cfg(share, path))
        self.result_sources = out
        self.accept()
