"""Server bez okna (Linux bez obrazovky):
  kinosal --server                      vyřizuje požadavky z mobilu
  kinosal --server-login pcloud         přihlášení ke cloudu z příkazové řádky (nebo onedrive)
"""
import logging
import secrets
import signal
import sys
import urllib.parse

from .. import cloud
from ..config import Settings
from .core import AppConfig, Server


def login(kind):
    st = Settings()
    state = cloud._b64(secrets.token_bytes(12))
    back = f"http://localhost:{cloud.PCLOUD_PORT}/"
    verifier = cloud._b64(secrets.token_bytes(48))
    if kind == "pcloud":
        url = "https://my.pcloud.com/oauth2/authorize?" + urllib.parse.urlencode(
            {"client_id": cloud.PCLOUD_ID, "response_type": "token", "redirect_uri": back, "state": state})
    elif kind == "onedrive":
        back = back.rstrip("/")
        url = cloud.onedrive_auth_url(back, state, verifier)
    else:
        print("Zadejte pcloud nebo onedrive.")
        return 2
    print("1) Na libovolném počítači otevřete v prohlížeči tuto adresu a přihlaste se:\n\n" + url +
          "\n\n2) Prohlížeč pak ukáže, že stránku localhost nejde otevřít. To je v pořádku.\n"
          "   Zkopírujte celou adresu z adresního řádku a vložte ji sem:\n")
    got = input("> ").strip()
    try:
        if kind == "pcloud":
            acc = cloud.pcloud_from_redirect(got, state)
        else:
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(got).query).items()}
            if "code" not in q and "error" not in q:
                raise cloud.AuthError("v adrese chybí přihlášení")
            acc = cloud.onedrive_from_code(q, state, verifier, back)
    except cloud.CloudError as e:
        print(f"Přihlášení se nepovedlo: {e}")
        return 1
    st["clouds"] = [a for a in st.get("clouds") or [] if a.get("type") != kind] + [acc]
    cfg = AppConfig(st)
    cfg["enabled"] = True
    cfg["claim"] = [a["id"] for a in st["clouds"]]
    st.save()
    print(f"Hotovo: {cloud.label(acc)}. Tento počítač je teď server, spusťte ho příkazem:  kinosal --server")
    return 0


def run():
    logging.getLogger("kinosal").setLevel(logging.INFO)
    st = Settings()
    cloud.SAVE = st.save
    cfg = AppConfig(st)
    if not cfg["clouds"]:
        print("Nejdřív se přihlaste:  kinosal --server-login pcloud   (nebo onedrive)")
        return 2
    out = []
    srv = Server(cfg, lambda k, d: out.append(d) if k == "replaced" else None)
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_a: srv.shutdown())
    print("Kinosál Server běží (Ctrl+C ukončí).")
    srv.start()
    while srv.thread.is_alive():
        srv.thread.join(1)
    if out:
        cfg["enabled"] = False
        st.save()
        print(f"Serverem je teď jiný počítač: {out[0]}")
    return 0


def main(argv):
    if "--server-login" in argv:
        i = argv.index("--server-login")
        return login(argv[i + 1] if len(argv) > i + 1 else "")
    return run()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
