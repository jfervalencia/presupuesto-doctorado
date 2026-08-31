"""Reglas de negocio del programa: generación automática del plan de
6 semestres para un estudiante nuevo, proyección de tarifas año a año, y
ajuste del presupuesto a lo realmente ejecutado al cerrar un semestre."""

from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from .models import (
    ConceptoTarifa,
    Estudiante,
    Matricula,
    PeriodoAcademico,
    PresupuestoItem,
    RubroGasto,
    SemestreEstudiante,
    TarifaAnual,
    TipoSemestre,
)

ORDEN_TIPO_SEMESTRE = [
    TipoSemestre.NORMAL_1,
    TipoSemestre.NORMAL_2,
    TipoSemestre.NORMAL_3,
    TipoSemestre.NORMAL_4,
    TipoSemestre.NORMAL_5,
    TipoSemestre.NORMAL_6,
]

HORAS_PROFESOR_VISITANTE = 2 * 22  # 2 profesores x 22 horas cada uno
HORAS_JURADO_TESIS = 3 * 4  # 3 jurados x 4 horas cada uno


def siguiente_periodo(periodo):
    """Dado un PeriodoAcademico con código 'AAAA-1' o 'AAAA-2', obtiene o crea
    el período académico inmediatamente siguiente en la secuencia."""
    anio_str, semestre_str = periodo.codigo.split('-')
    anio, semestre = int(anio_str), int(semestre_str)
    if semestre == 1:
        siguiente_anio, siguiente_semestre = anio, 2
    else:
        siguiente_anio, siguiente_semestre = anio + 1, 1
    codigo = f'{siguiente_anio}-{siguiente_semestre}'
    orden = siguiente_anio * 10 + siguiente_semestre
    periodo_siguiente, _ = PeriodoAcademico.objects.get_or_create(
        codigo=codigo, defaults={'anio': siguiente_anio, 'orden': orden},
    )
    return periodo_siguiente


def obtener_o_proyectar_tarifa(anio, concepto):
    """Devuelve la TarifaAnual (anio, concepto). Si no existe, la proyecta
    encadenando el % de incremento sugerido desde el último año conocido,
    creando cada fila intermedia como un registro real y editable — así
    queda lista para corregirla cuando se conozca el incremento real de
    ese año."""
    tarifa = TarifaAnual.objects.filter(anio=anio, concepto=concepto).first()
    if tarifa:
        return tarifa

    anterior = (
        TarifaAnual.objects.filter(anio__lt=anio, concepto=concepto)
        .order_by('-anio')
        .first()
    )
    if anterior is None:
        raise ValueError(
            f'No hay ninguna tarifa registrada para "{ConceptoTarifa(concepto).label}" '
            f'en un año anterior a {anio}; registra al menos un año base en TarifaAnual primero.'
        )

    actual = anterior
    while actual.anio < anio:
        siguiente_valor = actual.valor_sugerido_siguiente_anio()
        actual, _ = TarifaAnual.objects.get_or_create(
            anio=actual.anio + 1,
            concepto=concepto,
            defaults={
                'valor': siguiente_valor,
                'porcentaje_incremento_sugerido': actual.porcentaje_incremento_sugerido,
            },
        )
    return actual


def generar_plan_semestres(estudiante):
    """Genera automáticamente los 6 semestres NORMAL_1..NORMAL_6 de un
    estudiante nuevo, con su matrícula y el presupuesto de gasto fijo por
    semestre del programa. Devuelve una lista de advertencias (ej. si el
    estudiante ya tenía semestres, o si el flujo de caja presupuestado
    global queda negativo)."""
    if estudiante.semestres.exists():
        return [f'{estudiante} ya tenía semestres registrados; no se generó ningún plan automático.']

    rubro_honorarios = RubroGasto.objects.get(orden=1)
    rubro_inscripciones = RubroGasto.objects.get(orden=2)
    rubro_tiquete_congreso = RubroGasto.objects.get(orden=3)
    rubro_estancia = RubroGasto.objects.get(orden=4)
    rubro_lab = RubroGasto.objects.get(orden=5)
    rubro_articulo = RubroGasto.objects.get(orden=6)

    with transaction.atomic():
        periodo = estudiante.periodo_ingreso
        flujo_acumulado = Decimal('0')

        for indice, tipo_semestre in enumerate(ORDEN_TIPO_SEMESTRE):
            if indice > 0:
                periodo = siguiente_periodo(periodo)
            anio = periodo.anio

            semestre = SemestreEstudiante.objects.create(
                estudiante=estudiante, periodo_academico=periodo, tipo_semestre=tipo_semestre,
            )
            valor_matricula = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.MATRICULA).valor
            matricula = Matricula.objects.create(semestre_estudiante=semestre, valor_base=valor_matricula)

            if indice in (0, 1):
                tarifa_hora = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.HORA_PROFESOR)
                items = [(rubro_honorarios, tarifa_hora.valor * HORAS_PROFESOR_VISITANTE)]
            elif indice == 2:
                tarifa = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.MATERIALES_LAB)
                items = [(rubro_lab, tarifa.valor)]
            elif indice == 3:
                tarifa = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.ESTANCIA)
                items = [(rubro_estancia, tarifa.valor)]
            elif indice == 4:
                tarifa_inscripcion = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.INSCRIPCION_CONGRESO)
                tarifa_tiquete = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.TIQUETE_CONGRESO)
                items = [
                    (rubro_inscripciones, tarifa_inscripcion.valor),
                    (rubro_tiquete_congreso, tarifa_tiquete.valor),
                ]
            else:  # indice == 5
                tarifa_jurado = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.HORA_JURADO)
                tarifa_articulo = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.ARTICULO)
                items = [
                    (rubro_honorarios, tarifa_jurado.valor * HORAS_JURADO_TESIS),
                    (rubro_articulo, tarifa_articulo.valor),
                ]

            total_presupuesto_semestre = Decimal('0')
            for rubro, valor in items:
                PresupuestoItem.objects.create(semestre_estudiante=semestre, rubro=rubro, valor=valor)
                total_presupuesto_semestre += valor

            bolsa_semestre = matricula.total_ingreso * Decimal('60') / Decimal('100')
            flujo_acumulado = flujo_acumulado + bolsa_semestre - total_presupuesto_semestre

    advertencias = []
    if flujo_acumulado < 0:
        advertencias.append(
            f'El flujo de caja presupuestado global de {estudiante} queda negativo '
            f'({flujo_acumulado:,.0f}) al final del plan de 6 semestres. Revisa tarifas y descuentos.'
        )
    return advertencias


def calcular_flujo_caja(estudiante):
    """Calcula, en orden cronológico, el flujo de caja presupuestado y real
    acumulado de un estudiante (fórmulas de la especificación, sección 4)."""
    filas = []
    flujo_presupuestado = Decimal('0')
    flujo_real = Decimal('0')
    semestres = estudiante.semestres.select_related('periodo_academico').order_by('periodo_academico__orden')
    for semestre in semestres:
        matricula = getattr(semestre, 'matricula', None)
        total_ingreso = (
            matricula.total_ingreso
            if matricula is not None and matricula.total_ingreso is not None
            else Decimal('0')
        )
        bolsa_semestre = (total_ingreso * Decimal('60') / Decimal('100')).quantize(Decimal('1'))
        total_presupuesto = sum(
            (item.valor for item in semestre.presupuesto_items.all()), Decimal('0')
        )
        total_ejecutado = sum(
            (item.valor_ejecutado for item in semestre.ejecucion_items.all()), Decimal('0')
        )
        flujo_presupuestado += bolsa_semestre - total_presupuesto
        flujo_real += bolsa_semestre - total_ejecutado
        filas.append({
            'periodo': semestre.periodo_academico.codigo,
            'tipo_semestre': semestre.get_tipo_semestre_display(),
            'total_ingreso': total_ingreso,
            'bolsa_semestre': bolsa_semestre,
            'total_presupuesto': total_presupuesto,
            'total_ejecutado': total_ejecutado,
            'flujo_presupuestado': flujo_presupuestado,
            'flujo_real': flujo_real,
        })
    return filas


def resolver_estudiantes_para_consolidado(estudiante_ids, cohorte_ids):
    """Traduce una selección de filtros (ids de Estudiante y/o ids de
    PeriodoAcademico usados como cohorte de ingreso) a un queryset de
    Estudiante para calcular_consolidado(). Devuelve None si no se pidió
    ningún filtro (para que calcular_consolidado use su default de
    "todos los activos")."""
    if not estudiante_ids and not cohorte_ids:
        return None
    filtro = Q(pk__in=[]) if not estudiante_ids else Q(pk__in=estudiante_ids)
    if cohorte_ids:
        filtro |= Q(periodo_ingreso_id__in=cohorte_ids)
    return Estudiante.objects.filter(filtro).distinct()


def calcular_consolidado(estudiantes=None):
    """Consolidado por período académico: agrega ingresos, presupuesto de
    gasto y ejecución, con flujo de caja acumulado global (misma lógica de
    calcular_flujo_caja, pero sumando varios estudiantes en vez de uno solo
    — spec sección 4-5).

    `estudiantes`: queryset/iterable de Estudiante a incluir. Si es None
    (por defecto), incluye todos los estudiantes activos. Si se pasa
    explícitamente (selección puntual de estudiantes y/o cohortes), se usa
    tal cual, sin filtrar por activo — la selección explícita manda."""
    if estudiantes is None:
        estudiantes = Estudiante.objects.filter(activo=True)

    filas = []
    flujo_presupuestado = Decimal('0')
    flujo_real = Decimal('0')
    periodos = (
        PeriodoAcademico.objects.filter(semestres_estudiante__estudiante__in=estudiantes)
        .distinct()
        .order_by('orden')
    )
    for periodo in periodos:
        semestres = SemestreEstudiante.objects.filter(
            periodo_academico=periodo, estudiante__in=estudiantes,
        ).select_related('matricula')

        total_ingreso = sum(
            (
                s.matricula.total_ingreso
                for s in semestres
                if hasattr(s, 'matricula') and s.matricula.total_ingreso is not None
            ),
            Decimal('0'),
        )
        bolsa_semestre = (total_ingreso * Decimal('60') / Decimal('100')).quantize(Decimal('1'))
        total_presupuesto = sum(
            (item.valor for s in semestres for item in s.presupuesto_items.all()), Decimal('0')
        )
        total_ejecutado = sum(
            (item.valor_ejecutado for s in semestres for item in s.ejecucion_items.all()), Decimal('0')
        )
        flujo_presupuestado += bolsa_semestre - total_presupuesto
        flujo_real += bolsa_semestre - total_ejecutado
        filas.append({
            'periodo': periodo.codigo,
            'num_estudiantes': semestres.count(),
            'total_ingreso': total_ingreso,
            'bolsa_semestre': bolsa_semestre,
            'total_presupuesto': total_presupuesto,
            'total_ejecutado': total_ejecutado,
            'flujo_presupuestado': flujo_presupuestado,
            'flujo_real': flujo_real,
        })
    return filas


def ajustar_presupuesto_a_ejecutado(semestre_estudiante):
    """Al cerrar un semestre, sobreescribe el PresupuestoItem.valor de cada
    rubro con lo realmente ejecutado en ese rubro (de aquí en adelante,
    presupuesto == ejecución para ese semestre; se pierde el estimado
    original). Un rubro presupuestado sin ejecución queda en 0; un rubro
    ejecutado sin presupuesto previo se crea."""
    ejecutado_por_rubro = {}
    for item in semestre_estudiante.ejecucion_items.all():
        ejecutado_por_rubro[item.rubro_id] = ejecutado_por_rubro.get(item.rubro_id, Decimal('0')) + item.valor_ejecutado

    rubros_afectados = set(ejecutado_por_rubro) | set(
        semestre_estudiante.presupuesto_items.values_list('rubro_id', flat=True)
    )
    with transaction.atomic():
        for rubro_id in rubros_afectados:
            valor_final = ejecutado_por_rubro.get(rubro_id, Decimal('0'))
            PresupuestoItem.objects.update_or_create(
                semestre_estudiante=semestre_estudiante, rubro_id=rubro_id,
                defaults={'valor': valor_final},
            )
