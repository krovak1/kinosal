"""Ověřování certifikátů: kromě systémových i přibalené (certifi).

Windows si kořenové certifikáty stahují až ve chvíli, kdy je potřebuje Edge a podobně; Python si o ně říct neumí.
Na čerstvě nainstalovaném počítači pak selže třeba jen Microsoft (OneDrive), zatímco pCloud funguje."""
import logging
import ssl

log = logging.getLogger("kinosal.tls")


def setup():
    try:
        import certifi
        ca = certifi.where()
        make = ssl.create_default_context

        def context(*a, **kw):
            c = make(*a, **kw)
            c.load_verify_locations(ca)
            return c
        context().get_ca_certs()                       # soubor jde načíst
        ssl._create_default_https_context = context
    except Exception as e:
        log.info("přibalené certifikáty: %s", e)


def nettest(out):
    """Kinosal.exe --nettest výsledek.json: dosáhne aplikace na oba cloudy a přijme Microsoft její registraci?"""
    import json
    import urllib.request
    from . import cloud
    res = {}
    for name, url in (("pcloud", "https://eapi.pcloud.com/getdigest"), ("graph", cloud.GRAPH + "/$metadata")):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": cloud.UA}), timeout=30) as r:
                res[name] = r.status == 200
        except Exception as e:
            res[name] = str(e)
    try:                                              # neplatný kód: správná odpověď je „invalid_grant“
        cloud._token({"client_id": cloud.OD_CLIENT, "grant_type": "authorization_code", "code": "zkouska",
                      "redirect_uri": "http://localhost:1234", "code_verifier": "x" * 50, "scope": cloud.OD_SCOPES})
        res["microsoft"] = "?"
    except cloud.AuthError:
        res["microsoft"] = True
    except Exception as e:
        res["microsoft"] = str(e)
    res["ok"] = all(v is True for v in res.values())
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    return 0 if res["ok"] else 1
