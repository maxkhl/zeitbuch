import pytest

from app.config import Config, FieldConfig


def test_defaults_aus_konzept(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith("ZEITBUCH_"):
            monkeypatch.delenv(key)
    cfg = Config.from_env()
    assert cfg.port == 8000
    assert cfg.db == "/data/zeitbuch.db"
    assert cfg.yt == FieldConfig()
    assert cfg.yt.field_type == "Type"
    assert cfg.yt.attr_billable == "Abrechenbar"
    assert cfg.yt.attr_billable_no == "nein"
    assert not hasattr(cfg.yt, "work_nonbillable")
    assert cfg.yt.authors == ()
    assert cfg.yt.approved_author == ""  # kein Login als Default
    # Ohne URLs läuft auto im Mock
    assert not cfg.youtrack_real and not cfg.dolibarr_real


def test_feldkonfiguration_aus_env(monkeypatch):
    monkeypatch.setenv("ZEITBUCH_YT_FIELD_TYPE", "Typ")
    monkeypatch.setenv("ZEITBUCH_YT_VALUE_YES", "Yes")
    monkeypatch.setenv("ZEITBUCH_YT_AUTHORS", " max , assistent,")
    yt = FieldConfig.from_env()
    assert yt.field_type == "Typ"
    assert yt.value_yes == "Yes"
    assert yt.authors == ("max", "assistent")


def test_auto_waehlt_je_system(monkeypatch):
    cfg = Config(youtrack_url="https://yt.example", youtrack_token="t")
    cfg.validate()
    assert cfg.youtrack_real and not cfg.dolibarr_real


def test_real_verlangt_alle_zugaenge():
    with pytest.raises(ValueError, match="ZEITBUCH_DOLIBARR_KEY"):
        Config(backend="real", youtrack_url="https://yt.example", youtrack_token="t",
               dolibarr_url="https://doli.example").validate()


@pytest.mark.parametrize("kwargs, msg", [
    ({"backend": "x"}, "ZEITBUCH_BACKEND"),
    ({"port": 0}, "ZEITBUCH_PORT"),
    ({"youtrack_url": "ftp://x"}, "ZEITBUCH_YOUTRACK_URL"),
    ({"yt": FieldConfig(field_type="")}, "ZEITBUCH_YT_FIELD_TYPE"),
])
def test_ungueltige_werte(kwargs, msg):
    with pytest.raises(ValueError, match=msg):
        Config(**kwargs).validate()


def test_dolibarr_user_id(monkeypatch):
    monkeypatch.setenv("ZEITBUCH_DOLIBARR_USER_ID", "")
    assert Config.from_env().dolibarr_user_id == 0
    monkeypatch.setenv("ZEITBUCH_DOLIBARR_USER_ID", "7")
    assert Config.from_env().dolibarr_user_id == 7
    with pytest.raises(ValueError, match="ZEITBUCH_DOLIBARR_USER_ID"):
        Config(dolibarr_user_id=-1).validate()


def test_dolibarr_product_id(monkeypatch):
    monkeypatch.setenv("ZEITBUCH_DOLIBARR_PRODUCT_ID", "")
    assert Config.from_env().dolibarr_product_id == 0
    monkeypatch.setenv("ZEITBUCH_DOLIBARR_PRODUCT_ID", "12")
    assert Config.from_env().dolibarr_product_id == 12
    with pytest.raises(ValueError, match="ZEITBUCH_DOLIBARR_PRODUCT_ID"):
        Config(dolibarr_product_id=-3).validate()


def test_ganze_zahl(monkeypatch):
    monkeypatch.setenv("ZEITBUCH_PORT", "abc")
    with pytest.raises(ValueError, match="ganze Zahl"):
        Config.from_env()


def test_ziel_user_aus_env(monkeypatch):
    monkeypatch.setenv("ZEITBUCH_YT_APPROVED_AUTHOR", " max ")
    cfg = Config.from_env()
    assert cfg.yt.approved_author == "max"
    assert ("ZEITBUCH_YT_APPROVED_AUTHOR", "max") in cfg.yt.as_list()
    monkeypatch.setenv("ZEITBUCH_YT_APPROVED_AUTHOR", "")
    cfg = Config.from_env()  # leer ist erlaubt: Funktion aus
    assert cfg.yt.approved_author == ""
    assert ("ZEITBUCH_YT_APPROVED_AUTHOR", "(aus)") in cfg.yt.as_list()
