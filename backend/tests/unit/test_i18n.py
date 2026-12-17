from app import i18n
from app.tools import registry


def test_uz_latin():
    assert i18n.uz_latin("O'zbek g'alla ma'lumot") == "Oʻzbek gʻalla maʼlumot"
    assert i18n.uz_latin("'auto' — 'qa' kanali") == "'auto' — 'qa' kanali"


def test_pick_lang():
    assert i18n.pick_lang("ru-RU,ru;q=0.9") == "ru"
    assert i18n.pick_lang("en") == "en"
    assert i18n.pick_lang("de-DE") == "uz"
    assert i18n.pick_lang(None) == "uz"


def test_all_tool_texts_translated():
    core = [t for t in registry.all_tools() if (getattr(t.run, "__module__", "") or "") in registry.TOOL_MODULES]
    specs = [registry.tool_spec(t) for t in core]
    assert len(specs) >= 53
    assert i18n.coverage(specs) == []
    for lang in ("ru", "en"):
        for sp in specs:
            out = i18n.translate_spec(sp, lang)
            assert out["id"] == sp["id"] and out["lang"] == lang
            assert [p["name"] for p in out["params"]] == [p["name"] for p in sp["params"]]
    nd = next(s for s in specs if s["id"] == "indices.ndvi")
    assert i18n.translate_spec(nd, "en")["name"] == "NDVI — vegetation index"
    assert "ʻ" in i18n.translate_spec(nd, "uz")["name"]
