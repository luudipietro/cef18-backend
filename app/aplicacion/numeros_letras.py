"""Conversión de importes a letras para el comprobante ("Son pesos ...")."""
from decimal import Decimal

UNIDADES = ["", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once",
            "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve",
            "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro", "veinticinco", "veintiséis",
            "veintisiete", "veintiocho", "veintinueve"]
DECENAS = ["", "", "", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
CENTENAS = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos",
            "setecientos", "ochocientos", "novecientos"]


def _menor_mil(n: int) -> str:
    if n == 0:
        return ""
    if n == 100:
        return "cien"
    c, resto = divmod(n, 100)
    partes = [CENTENAS[c]] if c else []
    if resto < 30:
        partes.append(UNIDADES[resto])
    else:
        d, u = divmod(resto, 10)
        partes.append(DECENAS[d] + (f" y {UNIDADES[u]}" if u else ""))
    return " ".join(p for p in partes if p)


def _entero(n: int) -> str:
    if n == 0:
        return "cero"
    millones, resto = divmod(n, 1_000_000)
    miles, unidades = divmod(resto, 1000)
    partes = []
    if millones:
        partes.append("un millón" if millones == 1 else f"{_entero(millones)} millones")
    if miles:
        partes.append("mil" if miles == 1 else f"{_menor_mil(miles)} mil")
    if unidades:
        partes.append(_menor_mil(unidades))
    texto = " ".join(partes)
    # "uno" → "un" delante de "mil"/"millones" y al final de un importe ("veintiún pesos")
    return texto.replace("veintiuno mil", "veintiún mil").replace("uno mil", "un mil")


def numero_a_letras(monto: Decimal) -> str:
    monto = monto.quantize(Decimal("0.01"))
    entero = int(monto)
    centavos = int((monto - entero) * 100)
    texto = f"Son pesos {_entero(entero)}"
    if centavos:
        texto += f" con {centavos:02d}/100"
    return texto + "."
