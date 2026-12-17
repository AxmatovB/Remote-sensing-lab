"""Image Enhancement tool'lari: enhance.stretch, enhance.histeq, enhance.clahe, enhance.gamma,
enhance.gaussian, enhance.median, enhance.bilateral, enhance.dos.

Ko'rsatish uchun yaxshilashlar (stretch, histeq, clahe, gamma) natijasi 0..1 — fizik reflectance emas
(band_meta.unit = "0..1 (display)"). Filtrlar va DOS fizik birlikni saqlaydi.
Barcha tool'lar tanlangan kanallar ustida ishlaydi (standart: 'qa' dan tashqari hammasi), NaN saqlanadi.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

from ..engine import enhance as en
from .base import Output, Param, Tool, ToolContext, ToolError, register
from .raster import QA_NAMES, jsonable, meta_for, p_bands, p_input, report, selected_bands, step

CAT = "Image Enhancement"
DISPLAY_UNIT = "0..1 (display — fizik reflectance emas)"


def _make_run(fn: Callable[[np.ndarray, dict], tuple[np.ndarray, dict]], out_name: str, label: str,
              display: bool) -> Callable[[ToolContext], None]:
    def run(ctx: ToolContext) -> None:
        r = ctx.raster("input")
        sel = selected_bands(ctx, r)
        qa_sel = [b for b in sel if b.lower() in QA_NAMES]
        if qa_sel:
            raise ToolError("'qa' kanali sinf kodlaridan iborat — unga kontrast yoki filtr qo'llab bo'lmaydi.")
        keep = (not display) and bool(ctx.params.get("keep_other_bands", True))
        out, meta, info = {}, [], {}
        for i, n in enumerate(sel):
            step(ctx, i, len(sel), f"{n} kanali")
            res, inf = fn(r.bands[n], ctx.params)
            res = res.astype("float32", copy=False)
            res[~np.isfinite(r.bands[n])] = np.nan          # nodata maskasi saqlanadi
            out[n] = res
            meta.append(meta_for(r, n, unit=DISPLAY_UNIT) if display else meta_for(r, n))
            info[n] = inf
        if keep:                                            # asl kanal tartibi saqlanadi
            mm = dict(zip(out, meta))
            out = {n: (out[n] if n in out else r.bands[n]) for n in r.band_names}
            meta = [mm.get(n) or meta_for(r, n) for n in r.band_names]
        style = None
        if display:
            rgb = [b for b in ("red", "green", "blue") if b in out]
            style = ({"type": "rgb", "bands": rgb, "min": [0, 0, 0], "max": [1, 1, 1]} if len(rgb) == 3 else
                     {"type": "singleband", "band": sel[0], "min": 0, "max": 1, "cmap": "gray"})
        ctx.save_raster(out_name, out, r.grid, band_meta=meta, style=style, label=f"{r.name} ({label})")
        report(ctx, out_name, {"bands": sel, "per_band": info, "output_range": "0..1" if display else "asl birlik",
                              "kept_unchanged": [n for n in r.band_names if n not in sel] if keep else []})
        ctx.progress(100, "Tayyor")
    return run


def _keep_param() -> Param:
    return Param("keep_other_bands", "bool", "Boshqa kanallarni saqlash",
                 "Tanlanmagan kanallar (masalan qa) o'zgarmasdan natijaga qo'shiladi.", default=True, required=False,
                 advanced=True)


def _sq(v, default):
    return default if v is None else v


# ------------------------------------------------------------------ stretch
def _stretch(a, p):
    out, lim = en.linear_stretch(a, p.get("method") or "percentile", float(_sq(p.get("p_low"), 2)),
                                 float(_sq(p.get("p_high"), 98)), float(_sq(p.get("k"), 2)))
    return out, lim


register(Tool(
    id="enhance.stretch", category=CAT, name="Kontrastni cho'zish (Linear contrast stretch)",
    description="Kanal qiymatlarini 0..1 ga chiziqli cho'zadi: min–max, percentile (2–98%) yoki o'rtacha ± k·σ.",
    params=[p_input(), p_bands(),
            Param("method", "enum", "Usul", "", default="percentile",
                  options=[{"value": "percentile", "label": "Percentile"}, {"value": "minmax", "label": "Min–max"},
                           {"value": "stddev", "label": "Standard deviation (μ ± k·σ)"}]),
            Param("p_low", "number", "Pastki percentile", "", default=2, min=0, max=50, required=False, advanced=True),
            Param("p_high", "number", "Yuqori percentile", "", default=98, min=50, max=100, required=False, advanced=True),
            Param("k", "number", "k (σ soni)", "stddev usuli uchun.", default=2, min=0.5, max=5, required=False, advanced=True)],
    outputs=[Output("stretched", "raster", "Cho'zilgan raster (0..1)"), Output("report", "report", "Hisobot")],
    run=_make_run(_stretch, "stretched", "stretch", True),
    edu={
        "what": "Linear stretch — kanal qiymatlarining tor oralig'ini (reflectance odatda 0.02–0.3) ekranning to'liq "
                "yorqinlik oralig'iga yoyish.",
        "why": "Xom reflectance ekranda qorong'i va kontrastsiz ko'rinadi; cho'zish ko'z ilg'amaydigan farqlarni ko'rsatadi.",
        "inputs": "Raster va kanallar.",
        "formula": "out = clip((x − lo) / (hi − lo), 0, 1). Min–max: lo = min, hi = max. Percentile: lo = P2, hi = P98 "
                   "(chetdagi 2% piksellar 'to'yinadi'). Stddev: lo = μ − kσ, hi = μ + kσ.",
        "interpretation": "Natija 0..1 — faqat ko'rsatish uchun. Hisobotda har kanal uchun ishlatilgan lo/hi.",
        "limitations": "Min–max bitta yorqin piksel (tom, bulut) tufayli butun tasvirni xira qiladi — percentile barqarorroq. "
                       "Natijadan indeks hisoblamang.",
        "references": ["Richards J.A., 2013. Remote Sensing Digital Image Analysis, 5th ed., §4.3.",
                       "Gonzalez R.C., Woods R.E., 2018. Digital Image Processing, 4th ed., §3.2."],
    },
))


# ------------------------------------------------------------------ histeq
register(Tool(
    id="enhance.histeq", category=CAT, name="Gistogrammani tekislash (Histogram equalization)",
    description="Har bir kanal qiymatlarini shunday qayta taqsimlaydiki, natija gistogrammasi taxminan tekis bo'ladi.",
    params=[p_input(), p_bands()],
    outputs=[Output("equalized", "raster", "Tekislangan raster (0..1)"), Output("report", "report", "Hisobot")],
    run=_make_run(lambda a, p: en.histogram_equalize(a), "equalized", "histeq", True),
    edu={
        "what": "Histogram equalization — har piksel o'z qiymatining kumulyativ ulushi (CDF) bilan almashtiriladi.",
        "why": "Ko'p piksel to'plangan qiymatlar oralig'iga ko'proq yorqinlik darajasi beriladi — umumiy kontrast "
               "maksimal bo'ladi, mayda detallar ko'rinadi.",
        "inputs": "Raster va kanallar.",
        "formula": "out(x) = CDF(x) = (x dan kichik yoki teng piksellar soni) / N. Natija 0..1, gistogrammasi tekis (uniform).",
        "interpretation": "Natijada har 10% yorqinlik oralig'iga taxminan 10% piksel to'g'ri keladi. Faqat vizual tahlil uchun.",
        "limitations": "Nisbiy qiymatlar buziladi (chiziqli emas) — indeks, klassifikatsiya va sanalararo taqqoslash uchun "
                       "yaroqsiz. Bir xil qiymatli ko'p piksellar (masalan, suv) bitta pog'onaga tushadi.",
        "references": ["Gonzalez R.C., Woods R.E., 2018. Digital Image Processing, 4th ed., §3.3."],
    },
))


# ------------------------------------------------------------------ clahe
register(Tool(
    id="enhance.clahe", category=CAT, name="CLAHE (Contrast Limited Adaptive Histogram Equalization)",
    description="Tasvirni plitkalarga bo'lib, har birida cheklangan gistogramma tekislash qiladi — mahalliy kontrast oshadi.",
    params=[p_input(), p_bands(),
            Param("clip_limit", "number", "Clip limit", "Kontrast cheklovi: katta qiymat — kuchliroq effekt va shovqin.",
                  default=2.0, min=0.5, max=40),
            Param("tile", "integer", "Plitka soni (tile grid)", "Tasvir tile×tile bo'laklarga bo'linadi.", default=8, min=2, max=64)],
    outputs=[Output("clahe", "raster", "CLAHE natijasi (0..1)"), Output("report", "report", "Hisobot")],
    run=_make_run(lambda a, p: en.clahe(a, float(_sq(p.get("clip_limit"), 2.0)), int(_sq(p.get("tile"), 8))),
                  "clahe", "CLAHE", True),
    edu={
        "what": "CLAHE — adaptiv (mahalliy) histogram equalization, kontrast kuchayishi cheklangan holda.",
        "why": "Global tekislash yorug' va qorong'i hududlarni birga yaxshilay olmaydi; CLAHE har bo'lakda alohida "
               "ishlaydi — shahar ichidagi ko'chalar va soyadagi detallar ko'rinadi.",
        "inputs": "Raster, clip limit va plitka soni.",
        "formula": "Kanal P0.5–P99.5 bo'yicha 16-bitga o'tkaziladi → har plitka gistogrammasi clip_limit × o'rtacha "
                   "darajada kesiladi, ortiqchasi teng taqsimlanadi → CDF → plitkalar orasida bilinear interpolatsiya.",
        "interpretation": "Natija 0..1, faqat ko'rsatish uchun.",
        "limitations": "Bir xil yuzalarda (suv, cho'l) shovqinni kuchaytiradi; plitka chegaralarida artefakt bo'lishi mumkin. "
                       "NaN joylar median bilan to'ldirilib hisoblanadi, natijada yana NaN.",
        "references": ["Zuiderveld K., 1994. Contrast Limited Adaptive Histogram Equalization. Graphics Gems IV, 474–485.",
                       "OpenCV createCLAHE: https://docs.opencv.org/4.x/d5/daf/tutorial_py_histogram_equalization.html"],
    },
))


# ------------------------------------------------------------------ gamma
register(Tool(
    id="enhance.gamma", category=CAT, name="Gamma tuzatish (Gamma correction)",
    description="Percentile bo'yicha 0..1 ga cho'zib, keyin out = x^(1/γ) qo'llaydi: γ > 1 qorong'i joylarni yoritadi.",
    params=[p_input(), p_bands(),
            Param("gamma", "number", "γ (gamma)", "1 — o'zgarishsiz; 1.5–2.2 — yoritish; 0.5 — qoraytirish.",
                  default=1.5, min=0.1, max=5)],
    outputs=[Output("gamma", "raster", "Gamma natijasi (0..1)"), Output("report", "report", "Hisobot")],
    run=_make_run(lambda a, p: en.gamma_correct(a, float(_sq(p.get("gamma"), 1.5))), "gamma", "gamma", True),
    edu={
        "what": "Gamma correction — yorqinlikni chiziqsiz (darajali) o'zgartirish.",
        "why": "Reflectance taqsimoti qiyshiq: piksellarning ko'pi qorong'i tomonda. γ > 1 qorong'i qismdagi farqlarni "
               "kengaytiradi, yorug' qismni siqadi.",
        "inputs": "Raster va γ.",
        "formula": "n = clip((x − P2)/(P98 − P2), 0, 1);  out = n^(1/γ).",
        "interpretation": "γ = 2 da 0.25 → 0.5 bo'ladi (qorong'i piksel ikki baravar yorug'roq ko'rinadi), 1 → 1 o'zgarmaydi.",
        "limitations": "Faqat vizual; qiymatlar fizik ma'nosini yo'qotadi.",
        "references": ["Gonzalez R.C., Woods R.E., 2018. Digital Image Processing, 4th ed., §3.2 (power-law transformations)."],
    },
))


# ------------------------------------------------------------------ filtrlar
def _check_size(p) -> int:
    s = int(_sq(p.get("size"), 3))
    if s % 2 == 0:
        raise ToolError("Oyna o'lchami toq son bo'lishi kerak (3, 5, 7 ...).")
    return s


register(Tool(
    id="enhance.gaussian", category=CAT, name="Gauss filtri (Gaussian smoothing)",
    description="Gauss yadrosi bilan silliqlash — tasodifiy shovqinni kamaytiradi. NaN piksellar o'rtachaga qo'shilmaydi.",
    params=[p_input(), p_bands(),
            Param("sigma", "number", "σ (piksel)", "Silliqlash kuchi: 1 — yengil, 3 — kuchli.", default=1.0, min=0.3, max=10),
            _keep_param()],
    outputs=[Output("filtered", "raster", "Silliqlangan raster"), Output("report", "report", "Hisobot")],
    run=_make_run(lambda a, p: (en.gaussian(a, float(_sq(p.get("sigma"), 1.0))), {"sigma": p.get("sigma")}),
                  "filtered", "gaussian", False),
    edu={
        "what": "Gaussian filter — har piksel qo'shnilarining Gauss og'irlikli o'rtachasi bilan almashtiriladi (low-pass).",
        "why": "Sensor shovqini va 'tuz-murch' teksturani kamaytirish, klassifikatsiyadan oldin sinflarni bir xillashtirish.",
        "inputs": "Raster va σ (piksel).",
        "formula": "G(dx,dy) = exp(−(dx² + dy²)/(2σ²)); out = Σ G·x·w / Σ G·w, w = 1 haqiqiy piksel, 0 NaN "
                   "(normallangan konvolyutsiya — chekka piksellar buzilmaydi).",
        "interpretation": "Qiymatlar fizik birlikda qoladi (reflectance), faqat silliqroq.",
        "limitations": "Chegaralarni (dala chekkasi, yo'l) ham xiralashtiradi — chegarani saqlash uchun median yoki bilateral.",
        "references": ["Gonzalez R.C., Woods R.E., 2018. Digital Image Processing, 4th ed., §3.5."],
    },
))

register(Tool(
    id="enhance.median", category=CAT, name="Median filtri (Median filter)",
    description="Har piksel oyna ichidagi qiymatlar medianasi bilan almashtiriladi — impuls (tuz-murch) shovqinga qarshi.",
    params=[p_input(), p_bands(),
            Param("size", "integer", "Oyna o'lchami", "Toq son: 3, 5, 7, 9.", default=3, min=3, max=9), _keep_param()],
    outputs=[Output("filtered", "raster", "Median filtrlangan raster"), Output("report", "report", "Hisobot")],
    run=_make_run(lambda a, p: (en.median(a, _check_size(p)), {"size": _check_size(p)}), "filtered", "median", False),
    edu={
        "what": "Median filter — chiziqsiz filtr: oynadagi qiymatlar tartiblanib, o'rtadagisi olinadi.",
        "why": "Yakka yorqin/qorong'i piksellarni (shovqin, nuqsonli piksel) yo'qotadi, chegaralarni Gaussdan yaxshiroq saqlaydi. "
               "Klassifikatsiya natijasini silliqlashda ham ishlatiladi.",
        "inputs": "Raster va oyna o'lchami (3×3, 5×5 ...).",
        "formula": "out(i,j) = median{ x(i+di, j+dj) : |di|,|dj| ≤ (size−1)/2 }. NaN qo'shnilar eng yaqin haqiqiy piksel "
                   "qiymati bilan to'ldiriladi.",
        "interpretation": "Qiymatlar fizik birlikda qoladi.",
        "limitations": "Oyna kattalashgan sari ingichka obyektlar (yo'l, kanal) yo'qoladi.",
        "references": ["Gonzalez R.C., Woods R.E., 2018. Digital Image Processing, 4th ed., §3.6."],
    },
))

register(Tool(
    id="enhance.bilateral", category=CAT, name="Bilateral filtr (Edge-preserving smoothing)",
    description="Chegaralarni saqlab silliqlash: qo'shni piksel faqat qiymati yaqin bo'lsa o'rtachaga kuchli ta'sir qiladi.",
    params=[p_input(), p_bands(),
            Param("d", "integer", "Diametr (piksel)", "", default=5, min=3, max=15),
            Param("sigma_color", "number", "σ qiymat (sigma color)", "Kanal birligida. Reflectance uchun 0.02–0.1.",
                  default=0.05, min=0.0001, max=10),
            Param("sigma_space", "number", "σ masofa (piksel)", "", default=3.0, min=0.5, max=20), _keep_param()],
    outputs=[Output("filtered", "raster", "Bilateral natija"), Output("report", "report", "Hisobot")],
    run=_make_run(lambda a, p: (en.bilateral(a, int(_sq(p.get("d"), 5)), float(_sq(p.get("sigma_color"), 0.05)),
                                             float(_sq(p.get("sigma_space"), 3.0))),
                                {k: p.get(k) for k in ("d", "sigma_color", "sigma_space")}), "filtered", "bilateral", False),
    edu={
        "what": "Bilateral filter — og'irlik ham masofaga, ham qiymat farqiga bog'liq bo'lgan silliqlash.",
        "why": "Dala ichidagi shovqin kamayadi, lekin dala chegarasi, yo'l va suv qirg'og'i o'tkirligicha qoladi.",
        "inputs": "Raster, d, σ_color (kanal birligida), σ_space (piksel).",
        "formula": "w = exp(−‖p−q‖²/(2σ_space²)) · exp(−(x_p − x_q)²/(2σ_color²));  out_p = Σ w·x_q / Σ w.",
        "interpretation": "σ_color kichik bo'lsa faqat juda o'xshash qo'shnilar aralashadi. Qiymatlar fizik birlikda qoladi.",
        "limitations": "σ_color kanal birligiga bog'liq (reflectance 0..1 uchun standart 0.05). Gauss/medianga qaraganda sekinroq.",
        "references": ["Tomasi C., Manduchi R., 1998. Bilateral filtering for gray and color images. ICCV, 839–846."],
    },
))


# ------------------------------------------------------------------ DOS
def _dos(a, p):
    return en.dark_object_subtraction(a, p.get("method") or "percentile", float(_sq(p.get("percentile"), 0.01)),
                                      int(_sq(p.get("min_count"), 50)))


def _run_dos(ctx: ToolContext) -> None:
    _make_run(_dos, "dos", "DOS", False)(ctx)
    rep = ctx.reports.get("dos", {})
    rep["dark_values"] = {b: v.get("dark") for b, v in rep.get("per_band", {}).items()}
    lvl = str(ctx.raster("input").provenance.get("processing_level") or "")
    rep["warning"] = ("Kirish allaqachon atmosfera tuzatilgan (Sentinel-2 L2A / Landsat L2SP sirt reflectance). DOS bu yerda "
                      "faqat o'quv maqsadida — natijani fizik reflectance sifatida ishlatmang." +
                      (f" Processing level: {lvl}." if lvl else ""))
    ctx.report("dos", jsonable(rep))


register(Tool(
    id="enhance.dos", category=CAT, name="Qorong'i obyektni ayirish (Dark Object Subtraction, DOS)",
    description="Eng sodda atmosfera tuzatish usuli: har kanaldan eng qorong'i piksellar qiymati (havo yo'l nurlanishi) ayiriladi. "
                "O'quv uchun — L2A/L2SP ma'lumotlari allaqachon tuzatilgan.",
    params=[p_input(), p_bands(),
            Param("method", "enum", "Qorong'i qiymatni topish", "", default="percentile",
                  options=[{"value": "percentile", "label": "Percentile (masalan 0.01%)"},
                           {"value": "min_count", "label": "Kamida N piksel (Chavez uslubi)"},
                           {"value": "minimum", "label": "Minimum"}]),
            Param("percentile", "number", "Percentile (%)", "", default=0.01, min=0, max=5, required=False, advanced=True),
            Param("min_count", "integer", "N piksel", "", default=50, min=1, max=100000, required=False, advanced=True),
            _keep_param()],
    outputs=[Output("dos", "raster", "DOS natijasi"), Output("report", "report", "Hisobot")],
    run=_run_dos,
    edu={
        "what": "Dark Object Subtraction (DOS) — atmosfera sochilishini (Rayleigh va aerozol 'path radiance') taxminan "
                "ayirish. Tasvirdagi eng qorong'i obyekt (chuqur toza suv, qalin soya) haqiqatda ≈ 0 qaytaradi deb faraz qilinadi; "
                "sensor unda ko'rgan qiymat — atmosfera qo'shgan yorug'lik.",
        "why": "Atmosfera ayniqsa qisqa to'lqinlarda (ko'k, yashil) qiymatlarni oshiradi va kontrastni pasaytiradi. "
               "DOS buni oddiy, tasvirning o'zidan foydalanib tuzatadi (qo'shimcha o'lchovlarsiz).",
        "inputs": "Raster va qorong'i qiymatni topish usuli.",
        "formula": "dark_b = P_p(kanal_b) (yoki N-chi eng kichik qiymat);  out_b = max(0, x_b − dark_b). "
                   "Hisobotda har kanal uchun ayirilgan dark qiymat.",
        "interpretation": "Kutiladi: dark qiymat ko'k kanalda eng katta, NIR/SWIR da eng kichik (Rayleigh sochilishi ~λ⁻⁴). "
                          "MUHIM: Sentinel-2 L2A (Sen2Cor) va Landsat C2 L2SP (LaSRC) allaqachon to'liq atmosfera "
                          "tuzatilgan sirt reflectance — ularga DOS qo'llash tuzatishni ikki marta qilish bo'ladi. "
                          "Bu tool tamoyilni ko'rsatish uchun.",
        "limitations": "Atmosfera butun tasvirda bir xil deb faraz qilinadi; multiplikativ (o'tkazuvchanlik) ta'sirni "
                       "tuzatmaydi; tasvirda haqiqiy qorong'i obyekt bo'lmasa xato beradi.",
        "references": ["Chavez P.S. Jr., 1988. An improved dark-object subtraction technique for atmospheric scattering "
                       "correction of multispectral data. Remote Sensing of Environment 24(3), 459–479.",
                       "Chavez P.S. Jr., 1996. Image-based atmospheric corrections — revisited and improved. PE&RS 62(9)."],
    },
))
