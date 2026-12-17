"""Classification tool'lari: K-Means, ISODATA, Random Forest, SVM, threshold, majority filter, sieve,
ESA WorldCover asosida reference namunalar.

Sinflar rasteri kelishuvi: uint8, 0 = nodata, kanal nomi "class", band_meta[0]["classes"] — sinf nomlari
va ranglari (engine/postprocess.py ga qarang).
"""
from __future__ import annotations

import numpy as np

from ..engine import classify as C
from ..engine import postprocess as P
from ..engine.indices import INDICES
from ..engine.render import CMAPS, apply_cmap
from ..engine.vectorops import features_of
from .base import Output, Param, Tool, ToolContext, ToolError, register

CAT = "Classification"

# ---------------------------------------------------------------- umumiy yordamchilar (boshqa tool fayllari ham ishlatadi)


def parse_list(value) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [s.strip() for s in str(value).replace(";", ",").split(",") if s.strip()]


def resolve_bands(r, value) -> list[str]:
    names = parse_list(value) or C.default_feature_bands(r.band_names)
    missing = [b for b in names if b not in r.bands]
    if missing:
        raise ToolError(f"'{r.name}' datasetida {', '.join(missing)} kanal(lar)i yo'q. Mavjud: {', '.join(r.band_names)}")
    if not names:
        raise ToolError("Klassifikatsiya uchun kamida bitta kanal tanlang.")
    return names


def read_classes(ctx: ToolContext, name: str = "raster"):
    r = ctx.raster(name)
    try:
        cls, names, classes = P.classes_from_raster(r)
    except ValueError as e:
        raise ToolError(str(e)) from e
    if not (cls > 0).any():
        raise ToolError(f"'{r.name}' rasterida sinflangan piksel yo'q.")
    return r, cls, names, classes


def save_classes(ctx: ToolContext, name: str, cls: np.ndarray, grid, names: dict[int, str], *,
                 colors: dict | None = None, palette: str = "landcover", label: str | None = None,
                 description: str = "", provenance: dict | None = None, codes: list[int] | None = None) -> dict:
    codes = codes or sorted(set(int(c) for c in np.unique(cls) if c != 0) | set(names))
    classes = P.make_classes(codes, names, colors, palette)
    meta = [{"name": P.CLASS_BAND, "classes": classes, "description": description, "nodata": 0}]
    return ctx.save_raster(name, {P.CLASS_BAND: cls.astype(np.uint8)}, grid, band_meta=meta,
                           style=P.classes_style(classes), nodata=0, dtype="uint8", label=label,
                           colormap=P.colormap_from_classes(classes), provenance=provenance)


def _bands_param(desc_extra: str = "") -> Param:
    return Param("bands", "bands", "Kanallar (features)",
                 "Klassifikatsiyada ishlatiladigan kanallar. Bo'sh qoldirilsa — qa (SCL) dan boshqa barcha aks "
                 "ettiruvchi (reflective) kanallar." + desc_extra, default=None, required=False)


REFS_UNSUP = [
    "MacQueen J., 1967. Some methods for classification and analysis of multivariate observations. Proc. 5th Berkeley Symposium, 1, 281–297.",
    "Arthur D., Vassilvitskii S., 2007. k-means++: The advantages of careful seeding. Proc. SODA, 1027–1035.",
    "Richards J.A., 2013. Remote Sensing Digital Image Analysis, 5th ed. Springer (9-bob: Clustering).",
]

# ---------------------------------------------------------------- K-Means


def _unsup_report(ctx, r, res, names_used):
    ctx.report("bands", names_used)
    ctx.report("clusters", res["clusters"])
    ctx.report("class_areas", P.class_areas(res["labels"], r.grid, {c["cluster"]: f"Klaster {c['cluster']}" for c in res["clusters"]}))
    ctx.report("inertia", {"total": res["inertia"], "per_pixel": res["inertia_per_pixel"],
                           "note": "Inertia = Σ ||x − μ_k||² barcha piksellar bo'yicha (asl yoki standartlashtirilgan birliklarda)."})


def _save_unsup(ctx, r, res, label):
    k = len(res["clusters"])
    names = {c["cluster"]: f"Klaster {c['cluster']}" for c in res["clusters"]}
    save_classes(ctx, "classes", res["labels"], r.grid, names, palette="qualitative", label=label,
                 description="Nazoratsiz klasterlar: nomlar shartli, talqinni foydalanuvchi beradi", codes=list(range(1, k + 1)))


def run_kmeans(ctx: ToolContext) -> None:
    r = ctx.raster("raster")
    names = resolve_bands(r, ctx.params.get("bands"))
    p = ctx.params
    ctx.progress(5, f"K-Means: {p['n_clusters']} klaster, kanallar: {', '.join(names)}")
    try:
        res = C.kmeans(r.bands, names, r.valid, n_clusters=p["n_clusters"], max_iter=p["max_iter"],
                       sample=p["sample"], seed=p["seed"], standardize=bool(p.get("standardize")))
    except ValueError as e:
        raise ToolError(str(e)) from e
    ctx.check_cancelled()
    ctx.log(f"K-Means {res['iterations']} iteratsiyada yaqinlashdi ({res['fit_pixels']} piksel namunasida).")
    _save_unsup(ctx, r, res, f"K-Means ({p['n_clusters']} klaster)")
    _unsup_report(ctx, r, res, names)
    ctx.report("summary", {"algorithm": "K-Means (Lloyd, k-means++)", "clusters": p["n_clusters"],
                           "iterations": res["iterations"], "fit_pixels": res["fit_pixels"],
                           "valid_pixels": res["valid_pixels"], "standardized": res["standardized"]})
    ctx.progress(100)


register(Tool(
    id="classify.kmeans", category=CAT, name="K-Means klasterlash (unsupervised)",
    description="Piksellarni spektral o'xshashligi bo'yicha K ta klasterga ajratadi — o'quv namunasi kerak emas.",
    params=[
        Param("raster", "raster", "Kirish rasteri", "Ko'p kanalli reflectance raster (masalan data.acquire natijasi)."),
        _bands_param(),
        Param("n_clusters", "integer", "Klasterlar soni (K)", "2–15. Odatda kutilgan sinflardan 1.5–2 baravar ko'p olinadi, keyin birlashtiriladi.", default=6, min=2, max=15),
        Param("standardize", "bool", "Standartlashtirish (z-score)", "Kanallar turli birlikda bo'lsa (masalan reflectance + NDVI) yoqing.", default=False, required=False, advanced=True),
        Param("max_iter", "integer", "Maksimal iteratsiya", default=300, min=10, max=1000, advanced=True),
        Param("sample", "integer", "O'qitish namunasi (piksel)", "Markazlar shuncha tasodifiy pikselda topiladi, so'ng butun tasvir belgilanadi.", default=60000, min=1000, max=500000, advanced=True),
        Param("seed", "integer", "Tasodifiy seed", "Bir xil seed — bir xil natija (takrorlanuvchanlik).", default=42, min=0, max=2**31 - 1, advanced=True),
    ],
    outputs=[Output("classes", "raster", "Klasterlar rasteri"), Output("report", "report", "Klaster markazlari va maydonlar")],
    run=run_kmeans, heavy=True, version="2",
    edu={
        "what": "K-Means — nazoratsiz (unsupervised) klassifikatsiya: har bir piksel spektral fazoda (har kanal — bitta o'q) eng yaqin klaster markaziga biriktiriladi, markazlar esa klaster piksellarining o'rtachasi sifatida qayta hisoblanadi. Jarayon markazlar barqarorlashguncha takrorlanadi (Lloyd algoritmi).",
        "why": "O'quv namunasi bo'lmaganda hududdagi asosiy spektral guruhlarni (suv, o'simlik, tuproq, qurilma) tez ajratish, keyingi nazoratli klassifikatsiya uchun sinflarni rejalash va tasvir tuzilishini o'rganish uchun.",
        "inputs": "Ko'p kanalli reflectance raster; kanallar ro'yxati; klasterlar soni K. Boshlang'ich markazlar k-means++ usulida tanlanadi.",
        "formula": "Maqsad funksiyasi (inertia): J = Σ_{k=1..K} Σ_{x ∈ C_k} ||x − μ_k||²,  μ_k = (1/|C_k|) Σ_{x ∈ C_k} x. Har iteratsiyada: (1) C_k = {x : k = argmin_j ||x − μ_j||}, (2) μ_k yangilanadi.",
        "interpretation": "Klaster raqami sinf nomi EMAS. Hisobotdagi har klasterning o'rtacha spektri (mean) va taxminiy izoh (hint) bo'yicha talqin qiling: suv — NIR va SWIR juda past; o'simlik — RED past, NIR yuqori (NDVI > 0.4); tuproq/qurilma — barcha kanallarda o'rtacha-yuqori, SWIR yuqori. Klasterlar qorong'idan yorug'ga tartiblangan.",
        "limitations": "K ni oldindan berish kerak; natija boshlang'ich markazlarga bog'liq (seed). Evklid masofasi sferik, bir xil o'lchamli klasterlarni afzal ko'radi. Bir xil yer qoplami turli klasterlarga bo'linishi (yoritilganlik, soya) yoki turli qoplamlar bitta klasterga tushishi mumkin. Fazoviy kontekst hisobga olinmaydi — 'tuz-murch' shovqini uchun majority filter qo'llang.",
        "references": REFS_UNSUP,
    }))

# ---------------------------------------------------------------- ISODATA


def run_isodata(ctx: ToolContext) -> None:
    r = ctx.raster("raster")
    names = resolve_bands(r, ctx.params.get("bands"))
    p = ctx.params
    ctx.progress(5, f"ISODATA: boshlang'ich {p['k_init']} klaster, chegaralar {p['k_min']}–{p['k_max']}")
    try:
        res = C.isodata(r.bands, names, r.valid, k_init=p["k_init"], k_min=p["k_min"], k_max=p["k_max"],
                        min_size_pct=p["min_size_pct"], split_std=p["split_std"], merge_dist=p["merge_dist"],
                        max_iter=p["max_iter"], sample=p["sample"], seed=p["seed"], standardize=bool(p.get("standardize")))
    except ValueError as e:
        raise ToolError(str(e)) from e
    for h in res["history"]:
        ctx.log(f"Iteratsiya {h['iteration']}: {h['clusters_before']} → {h['clusters_after']} klaster "
                f"(o'chirildi {h['removed_small']}, bo'lindi {h['split']}, birlashtirildi {h['merged']})")
    k = len(res["clusters"])
    _save_unsup(ctx, r, res, f"ISODATA ({k} klaster)")
    _unsup_report(ctx, r, res, names)
    ctx.report("iterations", res["history"])
    ctx.report("summary", {"algorithm": "ISODATA (soddalashtirilgan, Ball & Hall 1965)", "final_clusters": k,
                           "iterations": len(res["history"]), "fit_pixels": res["fit_pixels"],
                           "standardized": res["standardized"]})
    ctx.progress(100)


register(Tool(
    id="classify.isodata", category=CAT, name="ISODATA klasterlash (soddalashtirilgan)",
    description="K-Means'ga o'xshash, lekin klasterlar sonini o'zi moslaydi: kichiklarini o'chiradi, keng tarqalganlarini bo'ladi, yaqinlarini birlashtiradi.",
    params=[
        Param("raster", "raster", "Kirish rasteri", "Ko'p kanalli reflectance raster."),
        _bands_param(),
        Param("k_init", "integer", "Boshlang'ich klasterlar", default=6, min=2, max=20),
        Param("k_min", "integer", "Minimal klasterlar", default=2, min=1, max=20),
        Param("k_max", "integer", "Maksimal klasterlar", default=12, min=2, max=30),
        Param("split_std", "number", "Bo'lish chegarasi (σ)", "Klasterning biror kanaldagi standart og'ishi shundan katta bo'lsa — ikkiga bo'linadi (reflectance birliklarida).", default=0.05, min=0.001, max=10),
        Param("merge_dist", "number", "Birlashtirish masofasi", "Markazlar orasidagi Evklid masofa shundan kichik bo'lsa — birlashtiriladi.", default=0.05, min=0.0, max=10),
        Param("min_size_pct", "number", "Minimal klaster hajmi (%)", "Namuna piksellarining shu foizidan kichik klasterlar o'chiriladi.", default=1.0, min=0.0, max=20, advanced=True),
        Param("max_iter", "integer", "Maksimal iteratsiya", default=12, min=1, max=100, advanced=True),
        Param("standardize", "bool", "Standartlashtirish (z-score)", "Yoqilsa chegaralar z-birliklarda (masalan split_std 0.5, merge_dist 0.5).", default=False, required=False, advanced=True),
        Param("sample", "integer", "O'qitish namunasi (piksel)", default=40000, min=1000, max=300000, advanced=True),
        Param("seed", "integer", "Tasodifiy seed", default=42, min=0, max=2**31 - 1, advanced=True),
    ],
    outputs=[Output("classes", "raster", "Klasterlar rasteri"), Output("report", "report", "Iteratsiyalar tarixi va klasterlar")],
    run=run_isodata, heavy=True, version="2",
    edu={
        "what": "ISODATA (Iterative Self-Organizing Data Analysis Technique, Ball & Hall, 1965) — K-Means'ning kengaytmasi: klasterlar soni qat'iy emas. Bu platformadagi versiya SODDALASHTIRILGAN: har iteratsiyada (1) piksellar eng yaqin markazga biriktiriladi, (2) juda kichik klasterlar o'chiriladi, (3) toq iteratsiyalarda biror kanalda σ > split_std bo'lgan klaster shu kanal bo'yicha μ ± 0.5σ nuqtalarga bo'linadi, (4) juft iteratsiyalarda markazlari merge_dist dan yaqin klasterlar vaznli o'rtacha bilan birlashtiriladi.",
        "why": "Hududda nechta spektral sinf borligini oldindan bilmaganda — algoritm tarqoq klasterlarni bo'lib, o'xshashlarini birlashtirib, ma'lumotga mos sonni topishga harakat qiladi. ERDAS, ENVI kabi klassik dasturlarda keng ishlatiladi.",
        "inputs": "Raster va kanallar; k_init, k_min, k_max; split_std (bo'lish), merge_dist (birlashtirish), minimal klaster hajmi; iteratsiyalar soni.",
        "formula": "Biriktirish: k(x) = argmin_j ||x − μ_j||. Bo'lish: agar max_b σ_{k,b} > θ_S bo'lsa, μ_k → μ_k ± 0.5·σ_{k,b}·e_b. Birlashtirish: agar ||μ_i − μ_j|| < θ_C bo'lsa, μ = (n_i μ_i + n_j μ_j)/(n_i + n_j).",
        "interpretation": "Hisobotdagi iteratsiyalar tarixi klasterlar qanday bo'linib/birlashganini ko'rsatadi. Yakuniy klasterlarni o'rtacha spektri bo'yicha talqin qiling (K-Means kabi). Ko'p bo'linish — split_std kichik; ko'p birlashish — merge_dist katta.",
        "limitations": "Klassik ISODATA'ning hamma shartlari (o'rtacha masofa mezonlari, bir iteratsiyada birlashtirishlar soni L) kiritilmagan — natija ERDAS/ENVI natijasidan farq qilishi mumkin. Chegaralar (θ_S, θ_C) birlikka bog'liq va tajriba bilan tanlanadi. Fazoviy kontekst hisobga olinmaydi.",
        "references": ["Ball G.H., Hall D.J., 1965. ISODATA, a novel method of data analysis and pattern classification. Stanford Research Institute, Menlo Park.",
                       "Tou J.T., Gonzalez R.C., 1974. Pattern Recognition Principles. Addison-Wesley.",
                       "Jensen J.R., 2016. Introductory Digital Image Processing, 4th ed. Pearson (9-bob)."],
    }))

# ---------------------------------------------------------------- supervised (RF, SVM)


def parse_training(obj, class_field: str = "class_code", name_field: str = "class_name", what: str = "O'quv") -> tuple[list[dict], dict[int, str], list[str]]:
    try:
        feats = features_of(obj)
    except ValueError as e:
        raise ToolError(str(e)) from e
    if not feats:
        raise ToolError(f"{what} namunalari (vektor) bo'sh.")
    samples, names, warns = [], {}, []
    for i, f in enumerate(feats):
        pr = f["properties"]
        if class_field not in pr:
            raise ToolError(f"{what} namunasidagi {i + 1}-obyektda '{class_field}' atributi yo'q.")
        try:
            code = int(pr[class_field])
        except (TypeError, ValueError) as e:
            raise ToolError(f"'{class_field}' butun son bo'lishi kerak (obyekt {i + 1}: {pr[class_field]!r}).") from e
        if not 1 <= code <= 255:
            raise ToolError(f"Sinf kodi 1..255 oralig'ida bo'lishi kerak (obyekt {i + 1}: {code}).")
        nm = pr.get(name_field)
        if nm is not None and str(nm).strip():
            nm = str(nm).strip()
            if code in names and names[code] != nm:
                warns.append(f"Kod {code} uchun turli nomlar: '{names[code]}' va '{nm}' — birinchisi olindi.")
            names.setdefault(code, nm)
        samples.append({"geometry": f["geometry"], "class_code": code})
    for s in samples:
        names.setdefault(s["class_code"], f"Sinf {s['class_code']}")
    return samples, names, warns


def _parse_hex(v) -> tuple[int, int, int] | None:
    h = str(v or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return None
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return None


def training_class_style(obj, class_field: str = "class_code") -> tuple[dict[int, tuple[int, int, int]], dict[int, str]]:
    """O'quv namunalaridagi sinf ranglari va nomlari.

    Manbalar (ustuvorlik tartibida): (1) obyekt atributi `class_color` (yoki `color`) — `/training-sets/{id}/export`
    har obyektga yozadi; (2) vektor dataset uslubi `style.classes: [{value, label, color}]` (worker uni
    FeatureCollection'ning `style` a'zosi sifatida beradi). Hech biri bo'lmasa — bo'sh: `save_classes` standart
    LANDCOVER palitrasini (nom/kod bo'yicha) ishlatadi.
    """
    colors: dict[int, tuple[int, int, int]] = {}
    labels: dict[int, str] = {}
    if not isinstance(obj, dict):
        return colors, labels
    try:
        feats = features_of(obj)
    except ValueError:
        feats = []
    for f in feats:
        pr = f.get("properties") or {}
        try:
            code = int(pr.get(class_field))
        except (TypeError, ValueError):
            continue
        rgb = _parse_hex(pr.get("class_color") or pr.get("color"))
        if rgb and code not in colors:
            colors[code] = rgb
    st = obj.get("style") if isinstance(obj.get("style"), dict) else {}
    if st.get("classes") and st.get("by", class_field) == class_field:
        for c in st["classes"]:
            try:
                code = int(c.get("value"))
            except (TypeError, ValueError, AttributeError):
                continue
            rgb = _parse_hex(c.get("color"))
            if rgb:
                colors.setdefault(code, rgb)
            if c.get("label"):
                labels.setdefault(code, str(c["label"]))
    return colors, labels


def run_supervised(ctx: ToolContext, algorithm: str) -> None:
    r = ctx.raster("raster")
    names = resolve_bands(r, ctx.params.get("bands"))
    p = ctx.params
    cf = p.get("class_field") or "class_code"
    samples, cnames, warns = parse_training(ctx.vector("training"), cf, p.get("name_field") or "class_name")
    for w in warns:
        ctx.log(w, "warning")
    # sinf ranglari/nomlari o'quv namunalaridan (masalan xaritada chizilgan to'plam eksporti)
    tcolors, tlabels = training_class_style(ctx.vector("training"), cf)
    validation = None
    if isinstance(ctx.inputs.get("validation"), dict):
        validation, vnames, vw = parse_training(ctx.inputs["validation"], cf,
                                                p.get("name_field") or "class_name", "Validation")
        for k, v in vnames.items():
            cnames.setdefault(k, v)
        vcolors, vlabels = training_class_style(ctx.inputs["validation"], cf)
        for k, v in vcolors.items():
            tcolors.setdefault(k, v)
        for k, v in vlabels.items():
            tlabels.setdefault(k, v)
        ctx.log(f"Mustaqil validation to'plami: {len(validation)} obyekt — train/test bo'linishi o'rniga ishlatiladi.")
    for k, v in tlabels.items():
        if cnames.get(k) in (None, f"Sinf {k}"):
            cnames[k] = v
    if tcolors:
        ctx.log(f"Sinf ranglari o'quv namunalaridan olindi ({len(tcolors)} ta sinf); qolganlari — standart palitra.")
    ctx.progress(5, f"{'Random Forest' if algorithm == 'rf' else 'SVM'}: {len(samples)} o'quv obyekti, "
                    f"{len(set(s['class_code'] for s in samples))} sinf, kanallar: {', '.join(names)}")
    kw = {}
    if algorithm == "rf":
        kw = {"rf_trees": p["n_trees"], "rf_max_depth": p["max_depth"] or None}
    else:
        g = str(p.get("gamma") or "scale").strip()
        try:
            gamma = g if g in ("scale", "auto") else float(g)
        except ValueError as e:
            raise ToolError("gamma: 'scale', 'auto' yoki musbat son bo'lishi kerak.") from e
        kw = {"svm_c": p["C"], "svm_gamma": gamma}
    try:
        res = C.supervised(r.bands, names, r.valid, samples, r.grid, algorithm=algorithm, test_size=p["test_size"],
                           class_names=cnames, seed=p["seed"], validation=validation,
                           max_train_per_class=p.get("max_train_per_class") or None, progress=ctx.progress, **kw)
    except ValueError as e:
        raise ToolError(str(e)) from e
    acc = res["accuracy"]
    if acc["split"] == "mixed":
        ctx.log("Ba'zi sinflarda faqat bitta poligon bor — ular uchun pikselli bo'linish ishlatildi; aniqlik "
                "ortiqcha baholangan bo'lishi mumkin.", "warning")
    ctx.log(f"Aniqlik: OA = {acc['overall_accuracy']:.3f}, Kappa = {acc['kappa']:.3f} ({acc['n']} test piksel, bo'linish: {acc['split']})")
    title = "Random Forest" if algorithm == "rf" else "SVM (RBF)"
    save_classes(ctx, "classes", res["labels"], r.grid, cnames, codes=sorted(set(res["codes"])),
                 colors=tcolors or None, label=f"{title} klassifikatsiyasi",
                 description=f"{title}, nazoratli klassifikatsiya")
    ctx.report("accuracy", acc)
    ctx.report("training", res["training"])
    ctx.report("class_areas", P.class_areas(res["labels"], r.grid, cnames, codes=res["codes"]))
    ctx.report("bands", names)
    if algorithm == "rf":
        ctx.report("feature_importance", res["feature_importance"])
        ctx.report("summary", {"algorithm": title, "trees": p["n_trees"], "oob_score": round(res["oob_score"], 4),
                               "overall_accuracy": acc["overall_accuracy"], "kappa": acc["kappa"], "split": acc["split"]})
    else:
        ctx.report("summary", {"algorithm": title, "C": p["C"], "gamma": kw["svm_gamma"],
                               "support_vectors": res["support_vectors"], "overall_accuracy": acc["overall_accuracy"],
                               "kappa": acc["kappa"], "split": acc["split"]})
    ctx.progress(100)


def _sup_params(extra: list[Param]) -> list[Param]:
    return [
        Param("raster", "raster", "Kirish rasteri", "Ko'p kanalli reflectance raster."),
        Param("training", "vector", "O'quv namunalari (training)",
              "Nuqta yoki poligonlar; har birida class_code (butun son 1..255) va class_name atributlari. "
              "Har sinf uchun bir nechta, hudud bo'ylab tarqalgan poligon chizing."),
        Param("validation", "vector", "Validation namunalari (ixtiyoriy)",
              "Mustaqil ground truth. Berilsa — aniqlik shu namunalarda baholanadi.", required=False),
        _bands_param(),
        Param("test_size", "number", "Test ulushi", "Validation berilmaganda poligonlarning shu ulushi testga ajratiladi.", default=0.3, min=0.1, max=0.5),
        *extra,
        Param("class_field", "string", "Sinf kodi atributi", default="class_code", required=False, advanced=True),
        Param("name_field", "string", "Sinf nomi atributi", default="class_name", required=False, advanced=True),
        Param("seed", "integer", "Tasodifiy seed", default=42, min=0, max=2**31 - 1, advanced=True),
    ]


ACC_FORMULA = ("Confusion matrix: qator — reference, ustun — xarita. OA = Σ n_ii / N; PA_i (Producer's) = n_ii / n_i+ "
               "(omission = 1 − PA); UA_i (User's) = n_ii / n_+i (commission = 1 − UA); "
               "Kappa κ = (OA − Pe)/(1 − Pe), Pe = Σ n_i+·n_+i / N².")
ACC_INTERP = ("OA — to'g'ri klassifikatsiyalangan test piksellar ulushi. PA past — shu sinf xaritada 'tushib qolgan' "
              "(omission); UA past — xaritada shu sinf deb belgilangan joylarning ko'pi aslida boshqa sinf (commission). "
              "Kappa — tasodifiy moslikka nisbatan yaxshilanish (Pontius & Millones 2011 Kappa'ni tanqid qilgan — "
              "OA, PA, UA va matritsaning o'ziga ko'proq qarang). ")
SPLIT_NOTE = ("Train/test bo'linishi POLIGON bo'yicha: bitta poligon piksellari yo faqat train'da, yo faqat test'da. "
              "Sabab — fazoviy avtokorrelyatsiya: qo'shni piksellar deyarli bir xil, pikselli tasodifiy bo'linishda test "
              "piksellar o'qitish piksellarining 'qo'shnisi' bo'ladi va aniqlik sun'iy ravishda yuqori chiqadi. "
              "Eng ishonchlisi — mustaqil (alohida yig'ilgan) validation namunalari.")
SUP_REFS_COMMON = [
    "Congalton R.G., Green K., 2019. Assessing the Accuracy of Remotely Sensed Data: Principles and Practices, 3rd ed. CRC Press.",
    "Olofsson P. et al., 2014. Good practices for estimating area and assessing accuracy of land change. Remote Sensing of Environment 148, 42–57.",
    "Karasiak N., Dejoux J.-F., Monteil C., Sheeren D., 2022. Spatial dependence between training and test sets: another pitfall of classification accuracy assessment in remote sensing. Machine Learning 111, 2715–2740.",
    "Pontius R.G., Millones M., 2011. Death to Kappa. International Journal of Remote Sensing 32(15), 4407–4429.",
]

register(Tool(
    id="classify.random_forest", category=CAT, name="Random Forest klassifikatsiyasi",
    description="O'quv namunalari asosida ko'p qarorlar daraxti ansambli bilan nazoratli klassifikatsiya; aniqlikni baholash va kanallar ahamiyati bilan.",
    params=_sup_params([
        Param("n_trees", "integer", "Daraxtlar soni", default=200, min=10, max=1000),
        Param("max_depth", "integer", "Maksimal chuqurlik (0 — cheklanmagan)", default=0, min=0, max=100, advanced=True),
        Param("max_train_per_class", "integer", "Har sinfdan maks. o'qitish piksellari", "Katta poligonlarda tezlik uchun tasodifiy tanlanadi.", default=20000, min=100, max=200000, advanced=True),
    ]),
    outputs=[Output("classes", "raster", "Sinflar rasteri"), Output("report", "report", "Accuracy, feature importance, maydonlar")],
    run=lambda ctx: run_supervised(ctx, "rf"), heavy=True, version="3",
    edu={
        "what": "Random Forest (Breiman, 2001) — ko'p qarorlar daraxtlari ansambli. Har daraxt o'quv piksellarining bootstrap namunasi va har tugunda tasodifiy kanallar to'plami bilan quriladi; piksel sinfi daraxtlar ovozining ko'pchiligi bilan aniqlanadi.",
        "why": "Masofaviy zondlashda eng ko'p ishlatiladigan klassifikatorlardan biri: shovqinga chidamli, kanallar taqsimotiga talab qo'ymaydi, kam sozlash talab qiladi va kanallar ahamiyatini (feature importance) beradi.",
        "inputs": "Raster; class_code/class_name atributli nuqta yoki poligonlar (standart 5 sinf: Water, Vegetation, Urban Area, Bare Soil, Agriculture — yoki o'zingiznikilar); ixtiyoriy mustaqil validation; daraxtlar soni. " + SPLIT_NOTE,
        "formula": "Bashorat: ŷ(x) = mode{h_t(x), t = 1..T}. Tugun bo'linishi Gini bilan: G = 1 − Σ p_k². Feature importance — har kanal bo'yicha Gini kamayishining daraxtlar bo'yicha o'rtachasi (MDI). " + ACC_FORMULA,
        "interpretation": ACC_INTERP + "Feature importance yuqori kanallar sinflarni ajratishda ko'proq ishlatilgan (masalan suv/o'simlik uchun NIR va SWIR). OOB score — bootstrap'dan tashqari piksellarda baho (pikselli, shuning uchun optimistik).",
        "limitations": "Natija o'quv namunalari sifatiga bog'liq: aralash piksellar, noto'g'ri belgilangan poligonlar, kam vakillik qilingan sinflar xatoni oshiradi. MDI importance korrelyatsiyalangan kanallarda bo'linadi va ko'p qiymatli xususiyatlarni afzal ko'radi. Test piksellar poligonlardan olinadi — bu xarita bo'yicha aniqlikning statistik bahosi emas (buning uchun ehtimollik namunasi kerak, Olofsson et al. 2014).",
        "references": ["Breiman L., 2001. Random Forests. Machine Learning 45, 5–32.",
                       "Belgiu M., Drăguţ L., 2016. Random forest in remote sensing: A review of applications and future directions. ISPRS J. Photogramm. Remote Sens. 114, 24–31."] + SUP_REFS_COMMON,
    }))

register(Tool(
    id="classify.svm", category=CAT, name="SVM klassifikatsiyasi (RBF yadro)",
    description="Support Vector Machine bilan nazoratli klassifikatsiya: sinflar orasida maksimal chegara (margin) chizadi; aniqlikni baholash bilan.",
    params=_sup_params([
        Param("C", "number", "C (jarima parametri)", "Katta C — o'quv namunalariga qattiqroq moslashish (overfitting xavfi).", default=10.0, min=0.01, max=10000),
        Param("gamma", "string", "gamma (RBF)", "'scale' (1/(n_features·Var X)), 'auto' (1/n_features) yoki son.", default="scale", required=False),
        Param("max_train_per_class", "integer", "Har sinfdan maks. o'qitish piksellari", "SVM o'qitish vaqti namuna soniga kvadratik bog'liq.", default=1500, min=50, max=20000, advanced=True),
    ]),
    outputs=[Output("classes", "raster", "Sinflar rasteri"), Output("report", "report", "Accuracy va maydonlar")],
    run=lambda ctx: run_supervised(ctx, "svm"), heavy=True, version="3",
    edu={
        "what": "SVM (Cortes & Vapnik, 1995) sinflar orasida eng katta oraliq (margin) qoldiradigan ajratuvchi gipertekislikni topadi. RBF yadrosi orqali ma'lumot yuqori o'lchamli fazoga o'tkazilib, chiziqsiz chegaralar ham chiziladi. Ko'p sinf — 'one-vs-one' sxemasi. Kanallar avval standartlashtiriladi (z-score).",
        "why": "Kam o'quv namunasi bilan ham yaxshi umumlashadi, yuqori o'lchamli ma'lumotda (ko'p kanal) samarali — masofaviy zondlashda RF bilan birga eng ko'p qo'llanadigan usul.",
        "inputs": "Raster; class_code/class_name atributli nuqta yoki poligonlar; ixtiyoriy validation; C va gamma. " + SPLIT_NOTE,
        "formula": "Qaror funksiyasi: f(x) = sign(Σ_i α_i y_i K(x_i, x) + b), RBF yadro: K(x, x') = exp(−γ ||x − x'||²). Optimallash: min ½||w||² + C Σ ξ_i. " + ACC_FORMULA,
        "interpretation": ACC_INTERP + "Support vectors soni ko'p bo'lsa — sinflar spektral jihatdan ko'p aralashgan.",
        "limitations": "O'qitish vaqti namuna soniga O(n²–n³) bog'liq, shuning uchun har sinfdan cheklangan piksellar olinadi. C va γ ga sezgir — ideal holda cross-validation bilan tanlanadi. Feature importance bermaydi. Natija o'quv namunalari sifatiga bog'liq.",
        "references": ["Cortes C., Vapnik V., 1995. Support-vector networks. Machine Learning 20, 273–297.",
                       "Mountrakis G., Im J., Ogole C., 2011. Support vector machines in remote sensing: A review. ISPRS J. Photogramm. Remote Sens. 66(3), 247–259."] + SUP_REFS_COMMON,
    }))

# ---------------------------------------------------------------- threshold


def index_of(r, band: str) -> str | None:
    b = band.lower()
    if b in INDICES:
        return b
    tid = str(r.provenance.get("tool_id") or "")
    if tid.startswith("indices.") and tid.split(".", 1)[1] in INDICES and len(r.band_names) == 1:
        return tid.split(".", 1)[1]
    return None


def run_threshold(ctx: ToolContext) -> None:
    r = ctx.raster("raster")
    band = ctx.params.get("band") or r.band_names[0]
    arr = r[band]
    idx = index_of(r, band)
    breaks = parse_list(ctx.params.get("breaks"))
    labels = [s.strip() for s in str(ctx.params.get("labels") or "").split(";") if s.strip()] if not isinstance(
        ctx.params.get("labels"), list) else [str(x) for x in ctx.params["labels"]]
    if not breaks:
        if not idx:
            raise ToolError(f"'{band}' kanali uchun chegaralar (breaks) kiriting, masalan: 0, 0.2, 0.5. "
                            f"Standart chegaralar faqat indekslar uchun mavjud ({', '.join(INDICES)}).")
        interp = INDICES[idx]["interpretation"]
        b = [float(x[1]) for x in interp[:-1]]
        if not labels:
            labels = [f"{x[2]} ({x[0]}…{x[1]})" for x in interp]
        ctx.log(f"Standart chegaralar {INDICES[idx]['name']} talqin jadvalidan olindi: {b}")
    else:
        try:
            b = [float(x) for x in breaks]
        except ValueError as e:
            raise ToolError("Chegaralar sonlar bo'lishi kerak, vergul bilan: 0, 0.2, 0.5") from e
    if any(b[i] >= b[i + 1] for i in range(len(b) - 1)):
        raise ToolError("Chegaralar o'sish tartibida bo'lishi kerak.")
    n = len(b) + 1
    if len(labels) != n:
        if labels:
            ctx.log(f"Nomlar soni ({len(labels)}) sinflar soniga ({n}) teng emas — avtomatik nomlar ishlatildi.", "warning")
        labels = [f"< {b[0]:g}"] + [f"{b[i]:g} … {b[i + 1]:g}" for i in range(len(b) - 1)] + [f"≥ {b[-1]:g}"]
    ok = r.valid & np.isfinite(arr)
    cls = np.zeros(arr.shape, np.uint8)
    cls[ok] = (np.digitize(arr[ok], b, right=False) + 1).astype(np.uint8)
    names = {i + 1: labels[i] for i in range(n)}
    # ranglar: indeks rang shkalasidan (sinf o'rtasi bo'yicha) yoki viridis
    cmap = INDICES[idx]["cmap"] if idx else "viridis"
    if idx:
        lo, hi = INDICES[idx]["range"]
    else:
        v = arr[ok]
        lo, hi = (float(v.min()), float(v.max())) if v.size else (0.0, 1.0)
    edges = [lo] + b + [hi]
    mids = np.array([(max(lo, min(hi, edges[i])) + max(lo, min(hi, edges[i + 1]))) / 2 for i in range(n)])
    rgb = apply_cmap((mids - lo) / ((hi - lo) or 1), cmap if cmap in CMAPS else "viridis")
    colors = {i + 1: tuple(int(x) for x in rgb[i]) for i in range(n)}
    save_classes(ctx, "classes", cls, r.grid, names, colors=colors, codes=list(range(1, n + 1)),
                 label=f"Threshold: {band}", description=f"{band} chegaralar: {b}")
    ctx.report("thresholds", {"band": band, "index": idx, "breaks": b, "rule": "sinf i: b_{i-1} ≤ qiymat < b_i"})
    ctx.report("class_areas", P.class_areas(cls, r.grid, names, codes=list(range(1, n + 1))))
    ctx.progress(100)


register(Tool(
    id="classify.threshold", category=CAT, name="Chegaraviy klassifikatsiya (threshold)",
    description="Bitta kanalni (masalan NDVI) berilgan chegaralar bo'yicha sinflarga ajratadi. Indekslar uchun standart talqin chegaralari bor.",
    params=[
        Param("raster", "raster", "Kirish rasteri", "Odatda indeks natijasi (NDVI, NDWI, ...)."),
        Param("band", "band", "Kanal", "Bo'sh qoldirilsa — birinchi kanal.", required=False),
        Param("breaks", "string", "Chegaralar (breaks)", "O'suvchi sonlar, vergul bilan: 0, 0.2, 0.5 → 4 sinf. Indeks kanali uchun bo'sh qoldirsangiz — standart talqin chegaralari.", default="", required=False),
        Param("labels", "string", "Sinf nomlari", "Nuqta-vergul bilan, sinflar soni = chegaralar + 1: Suv; Tuproq; Siyrak o'simlik; Zich o'simlik", default="", required=False),
    ],
    outputs=[Output("classes", "raster", "Sinflar rasteri"), Output("report", "report", "Maydonlar")],
    run=run_threshold, version="2",
    edu={
        "what": "Eng oddiy klassifikatsiya: har bir piksel qiymati qaysi oraliqqa tushsa, o'sha sinfni oladi (density slicing).",
        "why": "Indekslar (NDVI, NDWI, NDBI) fizik ma'noga ega, shuning uchun oddiy chegaralar bilan suv, o'simlik, ochiq yer kabi xaritalarni tez va tushunarli olish mumkin.",
        "inputs": "Bitta kanal; o'suvchi chegaralar b_1 < b_2 < … < b_n; n+1 ta sinf nomi. Indeks kanali uchun chegaralar engine/indices.py dagi talqin jadvalidan olinadi.",
        "formula": "sinf(x) = 1, agar x < b_1;  i+1, agar b_i ≤ x < b_{i+1};  n+1, agar x ≥ b_n.",
        "interpretation": "Maydonlar jadvali har sinf egallagan hududni (ga, km², %) beradi. Chegaralarni gistogramma (stats.histogram) bo'yicha tekshirib sozlang.",
        "limitations": "Universal chegaralar yo'q: ular sensor, mavsum, atmosfera tuzatilishi va hududga bog'liq. Bitta kanal spektral aralashgan sinflarni (masalan qurilma va quruq tuproq NDBI'da) ajrata olmaydi.",
        "references": ["Rouse J.W. et al., 1974. Monitoring vegetation systems in the Great Plains with ERTS. NASA SP-351.",
                       "McFeeters S.K., 1996. The use of the NDWI in the delineation of open water features. IJRS 17(7), 1425–1432.",
                       "Jensen J.R., 2016. Introductory Digital Image Processing, 4th ed. Pearson."],
    }))

# ---------------------------------------------------------------- post-processing


def run_majority(ctx: ToolContext) -> None:
    r, cls, names, classes = read_classes(ctx)
    size = int(ctx.params["size"])
    iters = int(ctx.params.get("iterations") or 1)
    out = cls
    for _ in range(iters):
        out = P.majority_filter(out, size)
    changed = int(((out != cls) & (cls > 0)).sum())
    iso_before = int((P.component_sizes(cls) == 1).sum())
    iso_after = int((P.component_sizes(out) == 1).sum())
    ctx.log(f"Majority {size}×{size} ({iters} marta): {changed} piksel o'zgardi; yakka piksellar {iso_before} → {iso_after}")
    colors = {int(c["value"]): tuple(int(c["color"][i:i + 2], 16) for i in (1, 3, 5)) for c in classes}
    save_classes(ctx, "classes", out, r.grid, names, colors=colors, label=f"{r.name} — majority {size}×{size}",
                 description=f"Majority filter {size}×{size}")
    valid = int((cls > 0).sum())
    ctx.report("summary", {"window": f"{size}×{size}", "iterations": iters, "changed_pixels": changed,
                           "changed_percent": round(100 * changed / valid, 3) if valid else 0,
                           "isolated_pixels_before": iso_before, "isolated_pixels_after": iso_after})
    ctx.report("class_areas_before", P.class_areas(cls, r.grid, names))
    ctx.report("class_areas_after", P.class_areas(out, r.grid, names))
    ctx.progress(100)


register(Tool(
    id="classify.majority_filter", category=CAT, name="Majority filter (sinflarni silliqlash)",
    description="Har bir pikselga atrofidagi oynada eng ko'p uchragan sinfni beradi — yakka 'tuz-murch' piksellarni yo'qotadi.",
    params=[
        Param("raster", "raster", "Sinflar rasteri", "Klassifikatsiya natijasi (uint8, 0 = nodata)."),
        Param("size", "enum", "Oyna o'lchami", options=[{"value": 3, "label": "3×3"}, {"value": 5, "label": "5×5"}, {"value": 7, "label": "7×7"}], default=3),
        Param("iterations", "integer", "Takrorlash", default=1, min=1, max=5, advanced=True),
    ],
    outputs=[Output("classes", "raster", "Silliqlangan sinflar"), Output("report", "report", "O'zgargan piksellar")],
    run=run_majority, version="2",
    edu={
        "what": "Majority (mode) filtr — post-klassifikatsiya silliqlash: k×k oynadagi sinflar 'ovoz beradi', markaziy piksel eng ko'p ovoz olgan sinfga o'tadi. Teng ovozda piksel o'z sinfida qoladi; nodata (0) ovoz bermaydi va o'zgarmaydi.",
        "why": "Pikselli klassifikatorlar (K-Means, RF, SVM) qo'shni piksellarni hisobga olmaydi — natijada yakka, shovqinli piksellar ko'p bo'ladi. Filtr xaritani o'qishli qiladi va ko'pincha aniqlikni biroz oshiradi.",
        "inputs": "Sinflar rasteri; oyna o'lchami (3, 5, 7); takrorlashlar soni.",
        "formula": "c'(p) = argmax_c Σ_{q ∈ W_k(p)} [c(q) = c]  (teng bo'lsa c'(p) = c(p)).",
        "interpretation": "Hisobotda o'zgargan piksellar soni va yakka piksellar soni (oldin → keyin). Katta oyna kuchliroq silliqlaydi.",
        "limitations": "Ingichka chiziqli obyektlar (yo'llar, kanallar, daryo qirg'oqlari) va kichik dalalar yo'qolishi mumkin; burchaklar yumaloqlanadi. Sinf maydonlari biroz o'zgaradi.",
        "references": ["Lillesand T., Kiefer R., Chipman J., 2015. Remote Sensing and Image Interpretation, 7th ed. Wiley (post-classification smoothing).",
                       "Jensen J.R., 2016. Introductory Digital Image Processing, 4th ed. Pearson."],
    }))


def run_sieve(ctx: ToolContext) -> None:
    r, cls, names, classes = read_classes(ctx)
    mp, conn = int(ctx.params["min_pixels"]), int(ctx.params["connectivity"])
    out = P.sieve_filter(cls, mp, conn)
    changed = int(((out != cls) & (cls > 0)).sum())
    sb, sa = P.component_sizes(cls, conn), P.component_sizes(out, conn)
    small_before, small_after = int((sb < mp).sum()), int((sa < mp).sum())
    ctx.log(f"Sieve (< {mp} piksel, {conn}-bog'lanish): {changed} piksel o'zgardi; kichik bo'laklar {small_before} → {small_after}")
    if small_after:
        ctx.log(f"{small_after} ta kichik bo'lak qoldi: ular faqat nodata bilan o'ralgan (birlashtiradigan qo'shni sinf yo'q).", "warning")
    colors = {int(c["value"]): tuple(int(c["color"][i:i + 2], 16) for i in (1, 3, 5)) for c in classes}
    save_classes(ctx, "classes", out, r.grid, names, colors=colors, label=f"{r.name} — sieve {mp}",
                 description=f"Sieve: < {mp} piksel bo'laklar olib tashlandi")
    valid = int((cls > 0).sum())
    ctx.report("summary", {"min_pixels": mp, "min_area_ha": round(mp * float(np.mean(P.cell_area_m2(r.grid))) / 1e4, 4),
                           "connectivity": conn, "changed_pixels": changed,
                           "changed_percent": round(100 * changed / valid, 3) if valid else 0,
                           "components_before": int(sb.size), "components_after": int(sa.size),
                           "small_components_before": small_before, "small_components_after": small_after})
    ctx.report("class_areas_after", P.class_areas(out, r.grid, names))
    ctx.progress(100)


register(Tool(
    id="classify.sieve", category=CAT, name="Sieve (kichik bo'laklarni olib tashlash)",
    description="Belgilangan o'lchamdan kichik bog'langan piksel guruhlarini eng katta qo'shni sinfga qo'shadi (minimal xaritalash birligi).",
    params=[
        Param("raster", "raster", "Sinflar rasteri", "Klassifikatsiya natijasi (uint8, 0 = nodata)."),
        Param("min_pixels", "integer", "Minimal bo'lak (piksel)", "Shundan KICHIK bo'laklar olib tashlanadi. 10 m pikselda 10 piksel = 0.1 ga.", default=10, min=2, max=100000),
        Param("connectivity", "enum", "Bog'lanish", "4 — faqat yon qo'shnilar; 8 — diagonal ham.", options=[{"value": 4, "label": "4 (rook)"}, {"value": 8, "label": "8 (queen)"}], default=8),
    ],
    outputs=[Output("classes", "raster", "Tozalangan sinflar"), Output("report", "report", "O'zgargan piksellar")],
    run=run_sieve, version="2",
    edu={
        "what": "Sieve filtr (GDAL GDALSieveFilter) bog'langan bir xil sinfli piksellar guruhlarini topadi va o'lchami chegaradan kichiklarini eng katta qo'shni guruh sinfiga qo'shadi.",
        "why": "Minimal xaritalash birligini (MMU) ta'minlash: masalan 0.1 ga dan kichik dog'lar xaritada ma'nosiz. Majority filtrdan farqli o'laroq katta obyektlarning chegarasini o'zgartirmaydi.",
        "inputs": "Sinflar rasteri; minimal bo'lak o'lchami (piksel); bog'lanish (4 yoki 8).",
        "formula": "Bo'lak S (bir xil sinf, 4/8-bog'langan) uchun: agar |S| < N bo'lsa, S sinfi ← eng katta qo'shni bo'lak sinfi. Maydon: N × piksel maydoni (10 m uchun 100 m²).",
        "interpretation": "Hisobotda o'zgargan piksellar va kichik bo'laklar soni (oldin → keyin). Faqat nodata bilan o'ralgan kichik bo'laklar saqlanib qoladi.",
        "limitations": "Haqiqiy kichik obyektlar (alohida binolar, kichik hovuzlar) ham yo'qoladi. 8-bog'lanishda diagonal piksellar bitta obyekt hisoblanadi — natija 4-bog'lanishdan farq qiladi.",
        "references": ["GDAL: GDALSieveFilter — https://gdal.org/en/stable/programs/gdal_sieve.html",
                       "Saura S., 2002. Effects of minimum mapping unit on land cover data spatial configuration and composition. IJRS 23(22)."],
    }))

# ---------------------------------------------------------------- reference training data (ESA WorldCover)


def run_sample_reference(ctx: ToolContext) -> None:
    r = ctx.raster("raster")
    p = ctx.params
    ctx.progress(5, "ESA WorldCover 2021 v200 xaritasi raster gridiga o'qilmoqda (HTTP range)")
    try:
        wc, urls = C.read_worldcover(r.grid)
    except Exception as e:  # tarmoq/GDAL xatolari
        raise ToolError(f"ESA WorldCover'ni o'qib bo'lmadi ({type(e).__name__}: {e}). Tarmoq yoki proksi "
                        f"esa-worldcover.s3.eu-central-1.amazonaws.com ga ruxsat bermayotgan bo'lishi mumkin.") from e
    for u in urls:
        ctx.log(f"O'qildi: {u}")
    if not (wc > 0).any():
        raise ToolError("Raster hududida WorldCover ma'lumoti topilmadi.")
    valid = r.valid.copy()
    for b in C.default_feature_bands(r.band_names):
        valid &= np.isfinite(r.bands[b])
    fc, summary = C.stratified_reference_points(wc, valid, r.grid, p["n_per_class"], bool(p.get("homogeneous", True)), p["seed"])
    for s in summary:
        if s["sampled"] < p["n_per_class"]:
            ctx.log(f"'{s['class']}': faqat {s['available_pixels']} mos piksel bor — {s['sampled']} ta nuqta olindi.", "warning")
    vals, cnt = np.unique(wc[r.valid], return_counts=True)
    tot = int(cnt.sum()) or 1
    wc_comp = [{"worldcover_code": int(v), "class": C.WORLDCOVER_CLASSES.get(int(v), "nodata" if v == 0 else str(int(v))),
                "target": C.TARGET_CLASSES.get(C.WORLDCOVER_TO_TARGET.get(int(v), 0), "— (tashlanadi)"),
                "percent": round(100 * int(c) / tot, 2)} for v, c in zip(vals, cnt)]
    prov = {"real": True, "demo": False, "source": C.WORLDCOVER_SOURCE, "license": "CC BY 4.0",
            "citation": C.WORLDCOVER_CITATION, "urls": urls,
            "note": "Reference xaritaning o'z xatolari bor (ESA hisobotida global OA ≈ 76.7%); 2021 yil holati — "
                    "keyingi o'zgarishlar namunalarda xato bo'lib qoladi. Namunalarni xaritada vizual tekshiring.",
            "mapping": {str(k): C.TARGET_CLASSES[v] for k, v in C.WORLDCOVER_TO_TARGET.items()}}
    ctx.save_vector("training", fc, label="Reference namunalar (ESA WorldCover 2021)", provenance=prov,
                    style={"type": "vector", "by": "class_code",
                           "classes": P.make_classes(list(C.TARGET_CLASSES), C.TARGET_CLASSES)})
    ctx.report("samples", summary)
    ctx.report("worldcover_composition", wc_comp)
    ctx.report("mapping", [{"worldcover": f"{k} {C.WORLDCOVER_CLASSES[k]}", "target": C.TARGET_CLASSES[v]}
                           for k, v in C.WORLDCOVER_TO_TARGET.items()] +
               [{"worldcover": f"{k} {C.WORLDCOVER_CLASSES[k]}", "target": "— (tashlanadi)"} for k in (70, 90, 95, 100)])
    ctx.report("summary", {"points": len(fc["features"]), "per_class": p["n_per_class"],
                           "homogeneous_3x3": bool(p.get("homogeneous", True)), "source": C.WORLDCOVER_SOURCE,
                           "license": "CC BY 4.0"})
    ctx.progress(100)


register(Tool(
    id="classify.sample_reference", category=CAT, name="Reference o'quv namunalari (ESA WorldCover)",
    description="ESA WorldCover 2021 (10 m) xaritasidan raster hududida 5 sinf bo'yicha stratifikatsiyalangan tasodifiy o'quv nuqtalarini yaratadi.",
    params=[
        Param("raster", "raster", "Raster (hudud va grid)", "Nuqtalar shu raster chegarasida va yaroqli piksellarida olinadi."),
        Param("n_per_class", "integer", "Har sinfdan nuqtalar", default=200, min=5, max=5000),
        Param("homogeneous", "bool", "Faqat bir jinsli 3×3 joylar", "Chegara va aralash piksellardan qochish.", default=True, required=False),
        Param("seed", "integer", "Tasodifiy seed", default=42, min=0, max=2**31 - 1, advanced=True),
    ],
    outputs=[Output("training", "vector", "O'quv nuqtalari (class_code, class_name)"), Output("report", "report", "Namunalar soni")],
    run=run_sample_reference, version="1",
    edu={
        "what": "Mavjud global yer qoplami xaritasi (ESA WorldCover 2021 v200, 10 m, Sentinel-1/2 asosida) dan avtomatik o'quv namunalari olish. Sinflar moslashtiriladi: 80 Permanent water → Water; 10 Tree cover, 20 Shrubland, 30 Grassland → Vegetation; 40 Cropland → Agriculture; 50 Built-up → Urban Area; 60 Bare/sparse vegetation → Bare Soil; 70 Snow/ice, 90 Wetland, 95 Mangroves, 100 Moss/lichen — tashlanadi.",
        "why": "Qo'lda poligon chizish ko'p vaqt oladi. Reference xaritadan stratifikatsiyalangan namuna olish (har sinfdan teng son) — RF/SVM'ni tez sinab ko'rish va o'rganish uchun qulay.",
        "inputs": "Raster (hudud va 10 m grid uchun); har sinfdan nuqtalar soni; bir jinslilik filtri. WorldCover COG fayllari 3°×3° tile'lar (masalan N39E069) — faqat kerakli qismi HTTP range bilan o'qiladi.",
        "formula": "Stratifikatsiyalangan tasodifiy tanlash: har sinf c uchun mos piksellar to'plamidan n_c = min(N, |P_c|) ta piksel teng ehtimollik bilan (takrorlanmasdan) tanlanadi; nuqta — piksel markazi.",
        "interpretation": "Natija — class_code (1 Water, 2 Vegetation, 3 Urban Area, 4 Bare Soil, 5 Agriculture), class_name va asl WorldCover kodi atributli nuqtalar. Uni to'g'ridan-to'g'ri classify.random_forest yoki classify.svm ga training sifatida bering.",
        "limitations": "WorldCover — bu ground truth emas, xarita: ESA uning global aniqligini ≈ 76.7% (2021 v200) deb baholagan; ayrim sinflarda (shrubland, wetland, grassland) xato katta. 2021 yildan keyingi o'zgarishlar (yangi qurilish) noto'g'ri yorliq beradi. Aniqlik bahosi ham shu xatolarni o'z ichiga oladi — ilmiy ishda mustaqil ground truth bilan tekshiring. Nuqtalar alohida (bir pikselli) bo'lgani uchun train/test bo'linishi nuqtalar bo'yicha bo'ladi.",
        "references": ["Zanaga D. et al., 2022. ESA WorldCover 10 m 2021 v200. Zenodo. doi:10.5281/zenodo.7254221 (CC BY 4.0).",
                       "ESA WorldCover 2021 Product Validation Report v2.0 — https://esa-worldcover.org/en/data-access",
                       "Olofsson P. et al., 2014. Good practices for estimating area and assessing accuracy of land change. RSE 148."],
    }))
