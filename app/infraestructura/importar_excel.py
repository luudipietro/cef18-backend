"""Importa al sistema los socios, cobros y salidas de dinero del Excel anterior del club (Sistema 2026 .xlsm).

Uso (desde cef18-backend, con la base indicada en DATABASE_URL):
    uv run --with openpyxl python -m app.infraestructura.importar_excel importar "<ruta del .xlsm>" [--si]
    uv run --with openpyxl python -m app.infraestructura.importar_excel comparar "<ruta del .xlsm>"

`importar` BORRA socios, cargos, cobros, liquidaciones, caja y profesores (conserva usuarios y catálogos) y
vuelve a cargar todo desde el Excel. Pide confirmación escribiendo SI (o --si). Hacer un backup antes.

Qué se toma del Excel:
- Hoja «Jugador» → socios (categoría y arancel actuales). Los que no tienen ningún pago de cuota ni de seguro
  se cargan dados de baja y sin cargos.
- Hoja «Pagos», solo CUOTA y SEGURO → un cargo PAGADO por renglón (por el monto pagado) y un cobro por
  socio y día. Las cuotas y seguros que faltan (desde febrero o el mes de ingreso hasta el mes del último pago del
  Excel) quedan
  PENDIENTES con los montos actuales.
- Hoja «Salidas de Dinero»: TRANSFERENCIA y TARJETA se cruzan con los pagos (jugador, fecha y monto) y pasan a ser
  el medio de pago; GASTO, ADELANTO (como gasto, con la persona en el detalle) y DEVOLUCION → egresos de caja.
  MOROCHA no se importa. Una caja por día, fondo 0, cerrada sin diferencia.
- Liquidaciones: una por «Mes de Cierre». Cerradas las que tienen hoja Cierre* en el Excel (Marzo, Abril, …); el mes
  siguiente queda en borrador hasta el último pago. Con los montos por cuota del Excel.

`comparar` contrasta las liquidaciones cerradas con las hojas Cierre* del Excel (cantidad e importe por
categoría y tipo de cuota). No muestra datos personales.
"""
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from itertools import combinations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.aplicacion import caja as svc_caja
from app.aplicacion import liquidaciones as svc_liq
from app.aplicacion.cargos import nombre_periodo, periodos_entre
from app.aplicacion.dto import LiquidacionGenerar
from app.aplicacion.fechas import HORA_CLUB
from app.dominio import (Arancel, Cargo, Categoria, Cobro, CobroCargo, CobroMetodoPago, EstadoCargo, EstadoLiquidacion,
                         Liquidacion,
                         LiquidacionDetalle, MetodoPago, ModalidadSeguro, Persona, Producto, Rol, Socio,
                         TipoProducto, Usuario)
from app.dominio.caja import Caja, ConceptoEgreso, EstadoCaja, MovimientoCaja
from app.infraestructura.db import SessionLocal

D = Decimal
ANIO = 2026
PRIMER_MES = 2                 # la temporada empieza en febrero
OBS = "Importado del Excel"
ARANCELES = {"COMPLETA": "Completa", "HERMANO": "2 Hermanos", "3 HERMANOS": "3 Hermanos",
             "MEDIA BECA": "Media Beca", "BECA": "Beca"}
# Lo que el Excel le paga a los profesores por cada cuota hasta agosto (hojas Cierre*, columna MONTO). Desde
# septiembre cada hoja trae el suyo (el monto anterior × cuota actual / cuota anterior): se lee de la hoja.
MONTO_PROFESOR = {"Completa": D("9230"), "2 Hermanos": D("5460"), "3 Hermanos": D("4550"),
                  "Media Beca": D("4266.56"), "Beca": D(0)}
SEGURO_DETALLE = {"PagoUnico": "pago único", "1Cuota": "cuota 1/2", "2Cuota": "cuota 2/2"}
# Hojas de cierre del Excel: «cierreMarzo», «CierreAbril», …, «CierreSeptiembre», «CierreNov» (no «Cierres»)
MESES_HOJA = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "oct": 10,
              "nov": 11, "dic": 12}
TABLAS = ["cobro_cambio_fecha", "cobro_metodo_pago", "cobro_cargo", "movimiento_caja", "cobro", "cargo",
          "liquidacion_detalle", "liquidacion", "caja", "profesor_categoria", "profesor", "socio"]


# ---------------------------------------------------------------- lectura del Excel

def _sin_tildes(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _clave_nombre(s) -> str:
    return " ".join(_sin_tildes(str(s)).upper().split())


def _dni(v) -> str | None:
    if v is None:
        return None
    s = re.sub(r"\D", "", str(int(v)) if isinstance(v, float) else str(v))
    return s.lstrip("0") or None


def _fecha(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", v)
        if m:
            try:
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except ValueError:
                return None
    return None


PARTICULAS = {"de", "del", "la", "las", "los", "y"}


def _nombre_propio(s) -> str:
    palabras = " ".join(str(s or "").split()).split(" ")
    return " ".join(p.lower() if i and p.lower() in PARTICULAS else p[:1].upper() + p[1:].lower()
                    for i, p in enumerate(palabras) if p)


def _texto(v, largo: int) -> str | None:
    if v is None:
        return None
    s = " ".join(str(int(v) if isinstance(v, float) and v.is_integer() else v).split())
    return s[:largo] or None


@dataclass
class Pago:
    fila: int
    dni: str
    fecha: date
    monto: D
    concepto: str          # CUOTA / SEGURO
    detalle: object        # mes de la cuota o PagoUnico/1Cuota/2Cuota
    mes_cierre: int | None
    medios: dict[str, D] = field(default_factory=dict)   # parte pagada por transferencia o tarjeta; el resto, efectivo

    @property
    def sin_medio(self) -> D:
        return self.monto - sum(self.medios.values(), D(0))


@dataclass
class Jugador:
    dni: str
    apellido: str
    nombre: str
    clave: str             # nombre combinado normalizado (para cruzar transferencias)
    categoria: int
    arancel: str
    fecha_ingreso: date | None
    fecha_nacimiento: date | None
    genero: str | None
    domicilio: str | None
    tel_adulto: str | None
    tel_jugador: str | None
    pagos: list[Pago] = field(default_factory=list)


@dataclass
class Salida:
    fecha: date
    monto: D
    concepto: str
    persona: str
    detalle: str


@dataclass
class DatosExcel:
    jugadores: dict[str, Jugador]
    pagos: list[Pago]
    salidas: list[Salida]
    avisos: list[str]
    fin: date                   # último día con pagos o salidas de dinero
    cierres: dict[int, str]     # mes → hoja Cierre* del Excel (liquidaciones que el club ya cerró)
    montos_profesor: dict[int, dict[str, Decimal]]  # mes → arancel → monto por cuota según su hoja Cierre*


def _filas(wb, hoja: str):
    it = wb[hoja].iter_rows(values_only=True)
    next(it)
    return [r for r in it if r and any(v is not None for v in r)]


def leer_excel(ruta: str) -> DatosExcel:
    import warnings

    import openpyxl
    warnings.filterwarnings("ignore")
    wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    avisos: list[str] = []

    jugadores: dict[str, Jugador] = {}
    descartados = sin_nacimiento = 0
    for r in _filas(wb, "Jugador"):
        dni = _dni(r[3])
        apellido = str(r[1] or "").strip()
        if not dni or not apellido or apellido.upper() == "PRUEBA" or r[9] is None:
            descartados += 1
            continue
        arancel = ARANCELES.get(str(r[9]).strip().upper())
        if arancel is None or not isinstance(r[4], int):
            descartados += 1
            continue
        genero = str(r[12]).strip().upper()[:1] if r[12] else None
        nacimiento = _fecha(r[5])
        if nacimiento and 1 <= nacimiento.year < 100:          # «0013» en lugar de «2013»
            nacimiento = date(nacimiento.year + 2000, nacimiento.month, min(nacimiento.day, 28)
                              if nacimiento.month == 2 else nacimiento.day)
        if nacimiento and not 1990 <= nacimiento.year <= 2023:  # el Excel guardó el año de la carga
            nacimiento = None
            sin_nacimiento += 1
        jugadores[dni] = Jugador(
            dni=dni, apellido=_nombre_propio(apellido), nombre=_nombre_propio(r[2]),
            clave=_clave_nombre(r[11] or f"{r[1]} {r[2]}"), categoria=r[4], arancel=arancel,
            fecha_ingreso=_fecha(r[0]), fecha_nacimiento=nacimiento, genero=genero,
            domicilio=_texto(r[6], 150), tel_adulto=_texto(r[7], 30), tel_jugador=_texto(r[8], 30))
    if descartados:
        avisos.append(f"Jugador: {descartados} renglones sin DNI, de prueba o sin arancel/categoría (no se importan)")

    if sin_nacimiento:
        avisos.append(f"Jugador: {sin_nacimiento} fechas de nacimiento imposibles (2025/2026): quedan vacías")

    pagos: list[Pago] = []
    ajenos: list[Pago] = []      # extras, giras…: no se importan, pero también «consumen» transferencias
    otros = Counter()
    for i, r in enumerate(_filas(wb, "Pagos"), start=2):
        concepto = r[3]
        moneda = (str(r[6]).upper() if r[6] else "PESOS")
        dni = _dni(r[0])
        if concepto not in ("CUOTA", "SEGURO"):
            if dni in jugadores and moneda == "PESOS" and _fecha(r[1]) and isinstance(r[2], (int, float)):
                ajenos.append(Pago(fila=i, dni=dni, fecha=_fecha(r[1]), monto=D(str(r[2])), concepto=concepto,
                                   detalle=r[4], mes_cierre=None))
            continue
        if dni not in jugadores:
            otros[f"{concepto} de un DNI que no está en Jugador o es de prueba (no se importa)"] += 1
            continue
        if moneda != "PESOS":
            otros[f"{concepto} de ${r[2]} marcado en {moneda}: se toma como pesos"] += 1
        p = Pago(fila=i, dni=dni, fecha=_fecha(r[1]), monto=D(str(r[2] or 0)), concepto=concepto, detalle=r[4],
                 mes_cierre=r[5] if isinstance(r[5], int) else None)
        pagos.append(p)
        jugadores[dni].pagos.append(p)
    avisos += [f"Pagos: {v} {k}" for k, v in otros.items()]

    salidas = []
    for r in _filas(wb, "Salidas de Dinero"):
        f = _fecha(r[0])
        if f is None or not isinstance(r[1], (int, float)):
            continue
        salidas.append(Salida(fecha=f, monto=D(str(r[1])), concepto=str(r[2] or "").strip().upper(),
                              persona=str(r[3] or "").strip(), detalle=" ".join(str(r[4] or "").split())))

    _cruzar_transferencias(jugadores, pagos, ajenos, salidas, avisos)
    fechas = [p.fecha for p in pagos if p.fecha] + [s.fecha for s in salidas]
    cierres = hojas_cierre(wb.sheetnames)
    return DatosExcel(jugadores, pagos, salidas, avisos, fin=max(fechas), cierres=cierres,
                      montos_profesor={m: _montos_de_hoja(wb, h) for m, h in cierres.items()})


ETIQUETAS_CIERRE = {"COMPLETA": "Completa", "HERMANOS": "2 Hermanos", "3HERMANOS": "3 Hermanos",
                    "MEDIA BECA": "Media Beca"}


def _montos_de_hoja(wb, hoja: str) -> dict[str, Decimal]:
    """Columna MONTO del primer bloque (COMPLETA, HERMANOS, 3HERMANOS, MEDIA BECA) de una hoja Cierre*."""
    montos: dict[str, Decimal] = {}
    for r in wb[hoja].iter_rows(min_row=1, max_row=12, max_col=2, values_only=True):
        nombre = ETIQUETAS_CIERRE.get(str(r[0] or "").strip().upper())
        if nombre and nombre not in montos and isinstance(r[1], (int, float)) and r[1] > 0:
            montos[nombre] = D(str(round(r[1], 2)))
    return montos


def hojas_cierre(hojas: list[str]) -> dict[int, str]:
    salida = {}
    for h in hojas:
        m = re.fullmatch(r"cierre([a-záéíóú]+)", h.strip(), re.I)
        if m and m.group(1)[:3].lower() in MESES_HOJA:
            salida[MESES_HOJA[m.group(1)[:3].lower()]] = h
    return dict(sorted(salida.items()))


RX_TRANSF = re.compile(r"jug:\s*(.*?)\s*cat:\s*\S*\s*envia:.*?Fecha:\s*(\d+)/(\d+)/(\d+)", re.I)


def _cruzar_transferencias(jugadores, pagos, ajenos, salidas, avisos) -> None:
    """Cada TRANSFERENCIA/TARJETA de «Salidas» (jug: nombre, Fecha: dd/mm/aaaa, monto) se imputa a uno o más pagos.

    De lo más seguro a lo menos: mismo día e importe; suma de varios pagos del día; mismo importe a ±7 días; parte
    del único pago del día que queda (el resto fue en efectivo). Lo que no cruza no se usa.
    """
    por_jugador: dict[str, list[Pago]] = defaultdict(list)
    for p in pagos + ajenos:
        if p.monto > 0:
            por_jugador[jugadores[p.dni].clave].append(p)
    pendientes = []
    for s in salidas:
        m = RX_TRANSF.search(s.detalle) if s.concepto in ("TRANSFERENCIA", "TARJETA") else None
        if not m or s.monto <= 0:
            continue
        try:
            f = date(int(m.group(4)), int(m.group(3)), int(m.group(2)))
        except ValueError:
            f = s.fecha
        metodo = "Transferencia" if s.concepto == "TRANSFERENCIA" else "Tarjeta de débito"
        pendientes.append((por_jugador.get(_clave_nombre(m.group(1)), []), f, s.monto, metodo))

    def libres(lista, f):
        return [p for p in lista if not p.medios and p.fecha == f]

    def exacto(lista, f, monto):
        return next(([p] for p in libres(lista, f) if p.monto == monto), None)

    def suma(lista, f, monto):
        dia = libres(lista, f)
        return next((list(c) for n in (2, 3, 4) for c in combinations(dia, n) if sum(p.monto for p in c) == monto), None)

    def cercano(lista, f, monto):
        cerca = [p for p in lista if not p.medios and p.monto == monto and abs((p.fecha - f).days) <= 7]
        return [min(cerca, key=lambda p: abs((p.fecha - f).days))] if cerca else None

    def parcial(lista, f, monto):
        dia = libres(lista, f)
        return dia if len(dia) == 1 and dia[0].monto > monto else None

    for pasada in (exacto, suma, cercano, parcial):
        quedan = []
        for lista, f, monto, metodo in pendientes:
            hallados = pasada(lista, f, monto)
            if hallados is None:
                quedan.append((lista, f, monto, metodo))
                continue
            for p in hallados:
                p.medios[metodo] = min(p.monto, monto)
        pendientes = quedan
    marcados = Counter(m for p in pagos for m in p.medios)
    mixtos = sum(1 for p in pagos if p.medios and p.sin_medio > 0)
    avisos.append("Medios de pago: " + ", ".join(f"{k} {v}" for k, v in marcados.items())
                  + f", solo Efectivo {sum(1 for p in pagos if not p.medios)} (mixtos: {mixtos}). "
                  f"Transferencias sin un pago que coincida: {len(pendientes)}")


# ---------------------------------------------------------------- carga

def _usuario(db: Session, rol: Rol) -> Usuario:
    u = db.scalars(select(Usuario).where(Usuario.rol == rol, Usuario.activo).order_by(Usuario.id)).first()
    if u is None:
        u = db.scalars(select(Usuario).where(Usuario.rol == Rol.ADMIN, Usuario.activo).order_by(Usuario.id)).first()
    if u is None:
        raise SystemExit("No hay un administrador activo en la base.")
    return u


def _a_las(d: date, hora: int, minuto: int = 0) -> datetime:
    return datetime.combine(d, time(hora, minuto), tzinfo=HORA_CLUB)


def borrar_todo(db: Session) -> None:
    db.execute(text(f"TRUNCATE {', '.join(TABLAS)} RESTART IDENTITY"))
    db.execute(text("DELETE FROM persona WHERE id NOT IN (SELECT id FROM usuario)"))


def _cuotas_del_socio(j: Jugador) -> tuple[dict[int, Pago], list[str]]:
    """Mes → pago. Si un mes figura pagado dos veces, el segundo pago va al primer mes sin pagar."""
    por_mes: dict[int, Pago] = {}
    repetidos, avisos = [], []
    for p in sorted((p for p in j.pagos if p.concepto == "CUOTA"), key=lambda p: (p.fecha, p.fila)):
        mes = p.detalle if isinstance(p.detalle, int) else None
        if mes is None or not 1 <= mes <= 12:
            avisos.append(f"cuota con mes inválido (fila {p.fila} de Pagos): no se importa")
            continue
        if mes in por_mes:
            repetidos.append(p)
        else:
            por_mes[mes] = p
    inicio = max(PRIMER_MES, j.fecha_ingreso.month if j.fecha_ingreso and j.fecha_ingreso.year == ANIO else 1)
    for p in repetidos:
        libre = next((m for m in list(range(inicio, 13)) + list(range(PRIMER_MES, inicio)) if m not in por_mes), None)
        if libre is None:
            avisos.append(f"cuota repetida sin mes libre (fila {p.fila} de Pagos): no se importa")
            continue
        avisos.append(f"cuota del mes {p.detalle} pagada dos veces (fila {p.fila} de Pagos): se imputa al mes {libre}")
        por_mes[libre] = p
    return por_mes, avisos


def importar(db: Session, datos: DatosExcel) -> dict:
    secretario, admin = _usuario(db, Rol.SECRETARIO), _usuario(db, Rol.ADMIN)
    categorias = {c.anio_referencia: c for c in db.scalars(select(Categoria))}
    aranceles = {a.nombre: a for a in db.scalars(select(Arancel))}
    for nombre, monto in MONTO_PROFESOR.items():
        aranceles[nombre].monto_profesor = monto
    cuota = db.scalars(select(Producto).where(Producto.tipo == TipoProducto.CUOTA, Producto.activo)).first()
    seguro = db.scalars(select(Producto).where(Producto.tipo == TipoProducto.SEGURO, Producto.activo)).first()
    metodos = {m.nombre: m for m in db.scalars(select(MetodoPago))}
    precio_cuota_seguro = seguro.precio_cuota or (seguro.precio_base / 2)

    borrar_todo(db)
    personas_usuarios = {p.dni: p for p in db.scalars(select(Persona))}

    avisos = list(datos.avisos)
    cont = Counter()
    cargo_de_pago: dict[int, Cargo] = {}
    orden = sorted(datos.jugadores.values(), key=lambda j: (j.fecha_ingreso or datos.fin, j.apellido, j.nombre))
    for numero, j in enumerate(orden, start=1):
        persona = personas_usuarios.get(j.dni)
        if persona is None:
            persona = Persona(dni=j.dni, nombre=j.nombre, apellido=j.apellido)
            db.add(persona)
        persona.fecha_nacimiento = j.fecha_nacimiento
        persona.genero = j.genero
        persona.telefono = j.tel_jugador
        persona.direccion = j.domicilio
        db.flush()
        pagos_seguro = [p for p in j.pagos if p.concepto == "SEGURO"]
        en_cuotas = any(p.detalle in ("1Cuota", "2Cuota") for p in pagos_seguro) and \
            not any(p.detalle == "PagoUnico" for p in pagos_seguro)
        primer_pago = min((p.fecha for p in j.pagos), default=None)
        ingreso = j.fecha_ingreso or primer_pago or date(ANIO, PRIMER_MES, 1)
        activo = bool(j.pagos)
        arancel = aranceles[j.arancel]
        categoria = categorias.get(j.categoria)
        if categoria is None:
            categoria = Categoria(nombre=f"Cat. {j.categoria}", anio_referencia=j.categoria)
            db.add(categoria)
            db.flush()
            categorias[j.categoria] = categoria
            avisos.append(f"Se creó la categoría {j.categoria}")
        socio = Socio(id=persona.id, numero_socio=numero, fecha_ingreso=ingreso, categoria_id=categoria.id,
                      arancel_id=arancel.id,
                      modalidad_seguro=ModalidadSeguro.CUOTAS if en_cuotas else ModalidadSeguro.UNICO,
                      adulto_telefono=j.tel_adulto, activo=activo, fecha_baja=None if activo else datos.fin)
        db.add(socio)
        db.flush()  # el cargo no tiene relación ORM con el socio: hay que insertarlo antes
        cont["socios activos" if activo else "socios dados de baja"] += 1
        if not activo:
            continue

        # Cuotas: pagadas (por lo que se pagó) + pendientes hasta el mes del último pago, con el monto actual
        por_mes, av = _cuotas_del_socio(j)
        avisos += av
        inicio = max(date(ANIO, PRIMER_MES, 1), date(ingreso.year, ingreso.month, 1))
        meses = {int(p[5:]) for p in periodos_entre(inicio, date(ANIO, datos.fin.month, 1))} | set(por_mes)
        for mes in sorted(meses):
            periodo = f"{ANIO}-{mes:02d}"
            pago = por_mes.get(mes)
            if pago is not None:
                monto, estado = pago.monto, EstadoCargo.PAGADO
            else:
                monto = arancel.monto
                estado = EstadoCargo.PAGADO if monto == 0 else EstadoCargo.PENDIENTE
            c = Cargo(socio_id=socio.id, producto_id=cuota.id, periodo=periodo,
                      detalle=f"Cuota social · {nombre_periodo(periodo)}", monto_total=monto, estado=estado,
                      arancel_id=arancel.id, fecha_generacion=_a_las(pago.fecha if pago else inicio, 9))
            db.add(c)
            if pago is not None and pago.monto > 0:
                cargo_de_pago[id(pago)] = c
            cont[f"cuotas {estado.value.lower()}s"] += 1

        # Seguro: un cargo por pago + lo que falte según la modalidad
        hechos = Counter(p.detalle for p in pagos_seguro)
        faltan = []
        if en_cuotas:
            faltan = [d for d in ("1Cuota", "2Cuota") if not hechos[d]]
        elif not hechos["PagoUnico"]:
            faltan = ["PagoUnico"]
        for p in pagos_seguro:
            c = Cargo(socio_id=socio.id, producto_id=seguro.id,
                      detalle=f"{seguro.nombre} · {SEGURO_DETALLE.get(p.detalle, 'pago único')}",
                      monto_total=p.monto, estado=EstadoCargo.PAGADO, fecha_generacion=_a_las(p.fecha, 9))
            db.add(c)
            if p.monto > 0:
                cargo_de_pago[id(p)] = c
            cont["seguros pagados"] += 1
        for d in faltan:
            monto = seguro.precio_base if d == "PagoUnico" else precio_cuota_seguro
            db.add(Cargo(socio_id=socio.id, producto_id=seguro.id, detalle=f"{seguro.nombre} · {SEGURO_DETALLE[d]}",
                         monto_total=monto, estado=EstadoCargo.PENDIENTE, fecha_generacion=_a_las(inicio, 9)))
            cont["seguros pendientes"] += 1
    db.flush()

    # Cobros: uno por socio y día, en orden de fecha (el Nº de comprobante sigue la fecha)
    grupos: dict[tuple[date, str], list[Pago]] = defaultdict(list)
    for p in datos.pagos:
        if id(p) in cargo_de_pago:
            grupos[(p.fecha, p.dni)].append(p)
    socio_id = {p.dni: p.id for p in db.scalars(select(Persona).join(Socio, Socio.id == Persona.id))}
    for (fecha, dni), lista in sorted(grupos.items(), key=lambda x: (x[0][0], min(p.fila for p in x[1]))):
        total = sum((p.monto for p in lista), D(0))
        cobro = Cobro(socio_id=socio_id[dni], usuario_id=secretario.id, fecha_hora=_a_las(fecha, 12),
                      monto_total=total, observaciones=OBS)
        for p in lista:
            cobro.lineas.append(CobroCargo(cargo_id=cargo_de_pago[id(p)].id, monto_nominal=p.monto,
                                           descuento_pct=D(0), monto_cobrado=p.monto))
        por_metodo = Counter()
        for p in lista:
            for nombre, monto in p.medios.items():
                por_metodo[nombre] += monto
            if p.sin_medio > 0:
                por_metodo["Efectivo"] += p.sin_medio
        for nombre, monto in por_metodo.items():
            cobro.pagos.append(CobroMetodoPago(metodo_pago_id=metodos[nombre].id, monto=monto))
        db.add(cobro)
        cont["cobros"] += 1
    db.flush()

    # Egresos de caja
    for s in datos.salidas:
        if s.concepto in ("GASTO", "DEVOLUCION", "ADELANTO") and s.monto > 0:
            concepto = ConceptoEgreso.DEVOLUCION if s.concepto == "DEVOLUCION" else ConceptoEgreso.GASTO
            persona = "" if s.persona.upper() == "CEF" else s.persona
            if s.concepto == "ADELANTO":
                detalle = f"Adelanto a {persona or 'CEF'}" + (f": {s.detalle}" if s.detalle else "")
            else:
                detalle = (f"{persona}: " if persona else "") + s.detalle
            fh = _a_las(s.fecha, 13)
            db.add(MovimientoCaja(fecha_hora=fh, concepto=concepto, monto=s.monto, detalle=detalle[:200] or None,
                                  usuario_id=secretario.id, fecha_registro=fh))
            cont[f"egresos {s.concepto.lower()}"] += 1
        elif s.concepto not in ("TRANSFERENCIA", "TARJETA"):
            cont[f"salidas {s.concepto.lower() or 'sin concepto'} no importadas"] += 1
    db.flush()

    # Una caja por día con movimientos, cerrada sin diferencia
    dias = {f.astimezone(HORA_CLUB).date() for f in db.scalars(select(Cobro.fecha_hora))} | \
        {f.astimezone(HORA_CLUB).date() for f in db.scalars(select(MovimientoCaja.fecha_hora))}
    for d in sorted(dias):
        db.add(Caja(fecha=d, fondo_inicial=D(0), abierta_por=secretario.id, fecha_apertura=_a_las(d, 8)))
    db.flush()
    for caja in db.scalars(select(Caja)):
        saldo = svc_caja.dia(db, caja.fecha)["saldo"]
        caja.estado = EstadoCaja.CERRADA
        caja.efectivo_contado = saldo
        caja.saldo_esperado = saldo
        caja.diferencia = D(0)
        caja.observacion = f"{OBS}: sin arqueo real"
        caja.cerrada_por = secretario.id
        caja.fecha_cierre = _a_las(caja.fecha, 20)
        cont["cajas"] += 1
    db.commit()

    # Liquidaciones: el día de cierre de cada «Mes de Cierre» es el último cobro de cuota de ese mes
    hasta: dict[int, date] = {}
    for p in datos.pagos:
        if p.concepto == "CUOTA" and p.mes_cierre and id(p) in cargo_de_pago and p.fecha.year == ANIO:
            hasta[p.mes_cierre] = max(hasta.get(p.mes_cierre, p.fecha), p.fecha)
    cerrados = [m for m in datos.cierres if m in hasta]
    anterior = None
    usados = dict(MONTO_PROFESOR)

    def montos_del_mes(mes: int) -> None:
        usados.update(datos.montos_profesor.get(mes, {}))
        for nombre, monto in usados.items():
            aranceles[nombre].monto_profesor = monto
        db.flush()

    for mes in cerrados:
        montos_del_mes(mes)
        fin = hasta[mes]
        malos = [p for p in datos.pagos if p.concepto == "CUOTA" and p.mes_cierre == mes and id(p) in cargo_de_pago
                 and (p.fecha > fin or (anterior and p.fecha <= anterior))]
        if malos:
            avisos.append(f"Mes de cierre {mes}: {len(malos)} cuotas con fecha fuera del rango del cierre")
        liq = svc_liq.generar_borrador(db, LiquidacionGenerar(periodo=f"{ANIO}-{mes:02d}", fecha_hasta=fin), admin)
        svc_liq.cerrar(db, liq.id, admin)
        anterior = fin
        cont["liquidaciones cerradas"] += 1
    siguiente = (cerrados[-1] if cerrados else 2) + 1
    if siguiente <= 12:
        fin = hasta.get(siguiente, datos.fin)
        montos_del_mes(siguiente)    # el borrador y los aranceles quedan con los montos del último cierre
        svc_liq.generar_borrador(db, LiquidacionGenerar(periodo=f"{ANIO}-{siguiente:02d}", fecha_hasta=fin), admin)
        hasta[siguiente] = fin
        cont["liquidaciones en borrador"] += 1
    return {"conteos": cont, "avisos": avisos, "cierres": hasta}


# ---------------------------------------------------------------- comparación con las hojas Cierre*

def cierres_excel(ruta: str) -> dict[int, dict[tuple[int, str], tuple[int, D]]]:
    """Mes → {(categoría, arancel): (cantidad, importe)} según los valores guardados en las hojas Cierre*."""
    import warnings

    import openpyxl
    warnings.filterwarnings("ignore")
    wv = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    wf = openpyxl.load_workbook(ruta, read_only=True)
    salida: dict[int, dict] = {}
    for hoja in hojas_cierre(wv.sheetnames).values():
        valores = list(wv[hoja].iter_rows(values_only=True))
        formulas = list(wf[hoja].iter_rows(values_only=True))
        for fv, ff in zip(valores, formulas):
            f = ff[2] if len(ff) > 2 else None
            if not (isinstance(f, str) and "GETPIVOTDATA" in f):
                continue
            mes = re.search(r"Mes de Cierre\]\.&\[(\d+|\"&I1&\")\]", f).group(1)
            mes = int(valores[0][8] if not mes.isdigit() else mes)
            m_cat = re.search(r"Categoria\]\.&\[(\d+)\]", f)
            if m_cat is None:   # totales por tipo de cuota, sin categoría (CierreNov): no se comparan
                continue
            cat = int(m_cat.group(1))
            ar = ARANCELES[re.search(r"Cutoa mensual\]\.&\[([^\]]+)\]", f).group(1)]
            cant = fv[2] if isinstance(fv[2], int) else None
            imp = D(str(round(fv[3], 2))) if isinstance(fv[3], (int, float)) else None
            salida.setdefault(mes, {})[(cat, ar)] = (cant, imp)
    return salida


def comparar(db: Session, ruta: str) -> int:
    excel = cierres_excel(ruta)
    filas = db.execute(select(Liquidacion.periodo, Liquidacion.estado, Categoria.anio_referencia, Arancel.nombre,
                              LiquidacionDetalle.cantidad_cuotas, LiquidacionDetalle.importe_bruto,
                              LiquidacionDetalle.importe)
                       .join(LiquidacionDetalle, LiquidacionDetalle.liquidacion_id == Liquidacion.id)
                       .join(Categoria, Categoria.id == LiquidacionDetalle.categoria_id)
                       .join(Arancel, Arancel.id == LiquidacionDetalle.arancel_id)
                       .where(Liquidacion.estado != EstadoLiquidacion.ANULADA)).all()
    sistema: dict[int, dict] = defaultdict(dict)
    for periodo, _, cat, ar, cant, bruto, neto in filas:
        sistema[periodo.month][(cat, ar)] = (cant, bruto, neto)
    diferencias = 0
    print(f"{'Mes':>4} {'Excel cuotas':>13} {'Sist. cuotas':>13} {'Excel $':>16} {'Sistema $':>16}  Resultado")
    for mes in sorted(set(excel) | set(sistema)):
        e, s = excel.get(mes, {}), sistema.get(mes, {})
        legible = any(v[0] is not None for v in e.values())
        ce = sum(v[0] or 0 for v in e.values())
        ie = sum((v[1] or D(0) for v in e.values()), D(0))
        cs = sum(v[0] for v in s.values())
        is_ = sum((v[2] for v in s.values()), D(0))
        difs = []
        if legible:
            for k in sorted(set(e) | set(s)):
                ve, vs = e.get(k, (0, D(0))), s.get(k, (0, D(0), D(0)))
                # El Excel no redondea el monto por cuota (11.867,142857…); el sistema, a centavos por cuota
                if (ve[0] or 0) != vs[0] or abs((ve[1] or D(0)) - vs[2]) > D("0.01") * max(vs[0], 1):
                    difs.append((k, ve, vs))
        estado = "sin valores en el Excel (#REF!)" if not legible and e else "sin hoja de cierre" if not e else \
            "IGUAL" if not difs else f"{len(difs)} diferencias"
        print(f"{mes:>4} {ce if legible else '-':>13} {cs:>13} {str(ie) if legible else '-':>16} {str(is_):>16}  "
              f"{estado}")
        for (cat, ar), ve, vs in difs:
            print(f"       cat {cat} {ar}: Excel {ve[0]} cuotas ${ve[1]} · sistema {vs[0]} cuotas ${vs[2]}")
        diferencias += len(difs)
    return 1 if diferencias else 0


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] not in ("importar", "comparar"):
        print(__doc__)
        return 1
    accion, ruta = sys.argv[1], sys.argv[2]
    with SessionLocal() as db:
        if accion == "comparar":
            return comparar(db, ruta)
        base = db.execute(text("SELECT current_database()")).scalar()
        print(f"Leyendo {ruta} ...")
        datos = leer_excel(ruta)
        print(f"{len(datos.jugadores)} jugadores, {len(datos.pagos)} pagos de cuota/seguro, "
              f"{len(datos.salidas)} salidas de dinero.")
        print(f"Se va a BORRAR en la base «{base}»: socios, cargos, cobros, liquidaciones, caja y profesores "
              "(quedan usuarios y catálogos).")
        if "--si" not in sys.argv and input("Escribí SI para continuar: ").strip() != "SI":
            print("Cancelado.")
            return 1
        r = importar(db, datos)
        print("\nCargado:")
        for k, v in sorted(r["conteos"].items()):
            print(f"  {k}: {v}")
        print("Días de cierre:", ", ".join(f"{m} → {d:%d/%m}" for m, d in sorted(r["cierres"].items())))
        if r["avisos"]:
            print("\nAvisos:")
            for a in r["avisos"]:
                print(f"  - {a}")
        print()
        return comparar(db, ruta)


if __name__ == "__main__":
    sys.exit(main())
