"""Raster calculator: kanal nomlari ustida xavfsiz ifoda hisoblash.

Hech qachon `eval()` ishlatilmaydi. Ifoda Python `ast` moduli bilan tahlil qilinadi va faqat
oq ro'yxatdagi tugunlar (raqamlar, kanal nomlari, + − × ÷ **, taqqoslash, & | ~, ruxsat etilgan
funksiyalar) NumPy amallariga o'giriladi. Atribut, indeks, lambda, comprehension, string, import
va boshqa barcha tugunlar rad etiladi.

Misollar:
    (nir - red) / (nir + red)
    where(ndvi > 0.3, 1, 0)
    clip(nir * 2, 0, 1)
    (green > 0.1) & (nir < 0.2)

Qoidalar:
- 0 ga bo'lish natijasi NaN (inf emas).
- Mantiqiy amallar (& | ~ and or not) operandlarni "0 emas va NaN emas" deb bool'ga o'giradi.
- Taqqoslash natijasi 1/0 (float). NaN bilan taqqoslash 0 beradi; dataset tashqarisidagi piksellar
  oxirida NaN qilinadi (ToolContext darajasida).
"""
from __future__ import annotations

import ast
import math
from typing import Callable

import numpy as np

MAX_EXPR_LEN = 1000
MAX_NODES = 300


class CalcError(ValueError):
    """Ifoda xatosi (o'zbekcha xabar)."""


def _as_bool(x):
    x = np.asarray(x)
    if x.dtype == bool:
        return x
    with np.errstate(invalid="ignore"):
        return (x != 0) & np.isfinite(x)


def _safe_div(a, b):
    a = np.asarray(a, dtype="float64") if np.isscalar(a) else a
    b = np.asarray(b, dtype="float64") if np.isscalar(b) else b
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.true_divide(a, b)
        out = np.where(b == 0, np.nan, out)
    return out


def _safe_log(f):
    def g(x):
        with np.errstate(divide="ignore", invalid="ignore"):
            r = f(np.asarray(x, dtype="float64") if np.isscalar(x) else x)
        return np.where(np.isfinite(r), r, np.nan)
    return g


def _where(c, a, b):
    return np.where(_as_bool(c), a, b)


# nom -> (funksiya, argumentlar soni)
FUNCTIONS: dict[str, tuple[Callable, int]] = {
    "where": (_where, 3),
    "sqrt": (_safe_log(np.sqrt), 1),
    "log": (_safe_log(np.log), 1),
    "log10": (_safe_log(np.log10), 1),
    "exp": (np.exp, 1),
    "abs": (np.abs, 1),
    "minimum": (np.fmin, 2),
    "maximum": (np.fmax, 2),
    "clip": (lambda x, lo, hi: np.clip(x, lo, hi), 3),
    "isnan": (lambda x: np.isnan(np.asarray(x, dtype="float64")), 1),
}
CONSTANTS = {"pi": math.pi, "e": math.e}

_BINOPS = {
    ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply, ast.Div: _safe_div,
    ast.Pow: np.power,
    ast.BitAnd: lambda a, b: _as_bool(a) & _as_bool(b),
    ast.BitOr: lambda a, b: _as_bool(a) | _as_bool(b),
}
_CMPOPS = {ast.Gt: np.greater, ast.GtE: np.greater_equal, ast.Lt: np.less, ast.LtE: np.less_equal,
           ast.Eq: np.equal, ast.NotEq: np.not_equal}


def parse(expr: str, band_names: list[str]) -> tuple[ast.Expression, set[str]]:
    """Ifodani tekshiradi. Qaytaradi: (AST, ishlatilgan kanal nomlari). Xato bo'lsa CalcError."""
    if not isinstance(expr, str) or not expr.strip():
        raise CalcError("Ifoda bo'sh.")
    if len(expr) > MAX_EXPR_LEN:
        raise CalcError(f"Ifoda juda uzun (ko'pi bilan {MAX_EXPR_LEN} belgi).")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as e:
        raise CalcError(f"Ifodada sintaksis xatosi: {e.msg} (pozitsiya {e.offset}).") from e
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise CalcError("Ifoda juda murakkab.")
    used: set[str] = set()
    bands = set(band_names)

    for n in nodes:
        if isinstance(n, (ast.Expression, ast.Load)) or type(n) in _BINOPS or type(n) in _CMPOPS:
            continue
        if isinstance(n, (ast.BinOp, ast.Compare, ast.BoolOp, ast.And, ast.Or)):
            if isinstance(n, ast.BinOp) and type(n.op) not in _BINOPS:
                raise CalcError(f"'{type(n.op).__name__}' amali ruxsat etilmagan. Ruxsat: + - * / ** & | ~")
            continue
        if isinstance(n, ast.UnaryOp):
            if not isinstance(n.op, (ast.USub, ast.UAdd, ast.Invert, ast.Not)):
                raise CalcError("Bu unar amal ruxsat etilmagan.")
            continue
        if isinstance(n, (ast.USub, ast.UAdd, ast.Invert, ast.Not)):
            continue
        if isinstance(n, ast.Constant):
            if isinstance(n.value, bool) or not isinstance(n.value, (int, float)):
                raise CalcError("Ifodada faqat sonlar ishlatilishi mumkin (matn, None, True/False emas).")
            try:
                if not math.isfinite(float(n.value)):
                    raise OverflowError
            except OverflowError:
                raise CalcError("Ifodadagi son juda katta (float64 oralig'idan tashqarida).") from None
            continue
        if isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name) or n.func.id not in FUNCTIONS:
                fname = n.func.id if isinstance(n.func, ast.Name) else "?"
                raise CalcError(f"'{fname}' funksiyasi ruxsat etilmagan. Ruxsat etilganlar: {', '.join(FUNCTIONS)}.")
            if n.keywords:
                raise CalcError("Funksiyalarga nomli argument (kalit=qiymat) berib bo'lmaydi.")
            want = FUNCTIONS[n.func.id][1]
            if len(n.args) != want or any(isinstance(a, ast.Starred) for a in n.args):
                raise CalcError(f"'{n.func.id}' funksiyasi {want} ta argument oladi.")
            continue
        if isinstance(n, ast.Name):
            if n.id in bands:
                used.add(n.id)
            elif n.id in FUNCTIONS or n.id in CONSTANTS:
                pass
            else:
                raise CalcError(f"'{n.id}' nomi topilmadi. Mavjud kanallar: {', '.join(band_names) or '—'}.")
            continue
        raise CalcError(f"Ifodada ruxsat etilmagan element: {type(n).__name__}. "
                        "Faqat sonlar, kanal nomlari, arifmetika, taqqoslash va ro'yxatdagi funksiyalar mumkin.")
    # funksiya nomi faqat chaqiruv sifatida ishlatilishi kerak
    call_funcs = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
    for n in nodes:
        if isinstance(n, ast.Name) and n.id in FUNCTIONS and n.id not in bands and id(n) not in call_funcs:
            raise CalcError(f"'{n.id}' funksiya — uni qavs bilan chaqiring, masalan {n.id}(...).")
    return tree, used


def _ev(n: ast.AST, env: dict):
    if isinstance(n, ast.Expression):
        return _ev(n.body, env)
    if isinstance(n, ast.Constant):
        return np.float64(n.value)          # Python int emas — 9**9**9 kabi ulkan butun sonlar bo'lmaydi
    if isinstance(n, ast.Name):
        if n.id in env:
            return env[n.id]
        return np.float64(CONSTANTS[n.id])
    if isinstance(n, ast.BinOp):
        a, b = _ev(n.left, env), _ev(n.right, env)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            if isinstance(n.op, (ast.BitAnd, ast.BitOr)):
                return _BINOPS[type(n.op)](a, b)
            a = a.astype("float64") if isinstance(a, np.ndarray) and a.dtype == bool else a
            b = b.astype("float64") if isinstance(b, np.ndarray) and b.dtype == bool else b
            return _BINOPS[type(n.op)](a, b)
    if isinstance(n, ast.UnaryOp):
        v = _ev(n.operand, env)
        if isinstance(n.op, (ast.Invert, ast.Not)):
            return ~_as_bool(v)
        if isinstance(v, np.ndarray) and v.dtype == bool:
            v = v.astype("float64")
        return -v if isinstance(n.op, ast.USub) else +v
    if isinstance(n, ast.Compare):
        left = _ev(n.left, env)
        res = None
        for op, comp in zip(n.ops, n.comparators):
            right = _ev(comp, env)
            with np.errstate(invalid="ignore"):
                r = _CMPOPS[type(op)](left, right)
            res = r if res is None else (res & r)
            left = right
        return res
    if isinstance(n, ast.BoolOp):
        vals = [_as_bool(_ev(v, env)) for v in n.values]
        out = vals[0]
        for v in vals[1:]:
            out = (out & v) if isinstance(n.op, ast.And) else (out | v)
        return out
    if isinstance(n, ast.Call):
        f = FUNCTIONS[n.func.id][0]
        args = [_ev(a, env) for a in n.args]
        with np.errstate(over="ignore", invalid="ignore"):
            return f(*args)
    raise CalcError(f"Ruxsat etilmagan element: {type(n).__name__}")  # parse() bunga yo'l qo'ymaydi


def evaluate(expr: str, bands: dict[str, np.ndarray], shape: tuple[int, int] | None = None,
             chunk_rows: int = 512, on_chunk: Callable[[float], None] | None = None) -> np.ndarray:
    """Ifodani hisoblaydi va float32 massiv qaytaradi (inf/−inf → NaN).

    Ifoda pikselma-piksel (qo'shnilarsiz), shuning uchun qatorlar bo'laklari (chunk_rows) bo'yicha hisoblanadi —
    float64 oraliq massivlar butun rasterga emas, faqat bo'lakka ajratiladi (xotira tejaladi).
    on_chunk(ulush 0..1) — progress/cancel uchun chaqiriladi."""
    tree, used = parse(expr, list(bands))
    if shape is None:
        shape = next(iter(bands.values())).shape if bands else ()
    if len(shape) != 2:
        out = _ev(tree, {k: bands[k].astype("float64") for k in used})
        with np.errstate(over="ignore", invalid="ignore"):
            out = np.broadcast_to(np.asarray(out, dtype="float64"), shape).astype("float32")
        out[~np.isfinite(out)] = np.nan
        return out
    h, w = shape
    res = np.empty(shape, dtype="float32")
    step = max(1, int(chunk_rows))
    for r0 in range(0, h, step):
        r1 = min(h, r0 + step)
        env = {k: bands[k][r0:r1].astype("float64") for k in used}
        part = _ev(tree, env)
        with np.errstate(over="ignore", invalid="ignore"):     # float32 oralig'idan tashqari → inf → NaN
            res[r0:r1] = np.broadcast_to(np.asarray(part, dtype="float64"), (r1 - r0, w))
        if on_chunk:
            on_chunk(r1 / h)
    res[~np.isfinite(res)] = np.nan
    return res


def evaluate_scalar(expr: str, values: dict[str, float]) -> float | None:
    """Bitta piksel uchun (pixel trace)."""
    arrs = {k: np.array([[v]], dtype="float64") for k, v in values.items()}
    r = float(evaluate(expr, arrs, (1, 1))[0, 0])
    return r if math.isfinite(r) else None
