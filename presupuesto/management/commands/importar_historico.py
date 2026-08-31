"""Importa el histórico de un estudiante desde una hoja del Excel viejo.

Uso: manage.py importar_historico "Isabela-2021" "Isabela" [--activo]

Detección de columnas (fila 2 = etiqueta de semestre, fila 3 = período):
- "Semestre I".."Semestre VI" -> semestre normal 1..6.
- "PRORROGA n", o incluso sin etiqueta en fila 2 si fila 3 tiene un período
  válido y fila 4/6 tienen un valor real distinto de cero (columnas de
  prórroga que el Excel dejó sin rotular pero con los números ya puestos)
  -> semestre de prórroga; se clasifica como GRACIA / EXTENSION_ANIO_1 /
  EXTENSION_ANIO_2_MAS según qué tan cerca esté del 40%/50% de la tarifa
  base de ese año.
- Cualquier otra cosa ("Semestre N/A", "Aplaza", vacío, o con total_ingreso
  en 0 sin ser prórroga) -> se ignora, no se crea nada para esa columna.

El descuento (beca/egresado) se infiere como la diferencia entre el valor
"bruto" de esa columna (o la tarifa de referencia, en prórroga) y el total
de ingreso real — no depende de que la fila 5 esté diligenciada.
"""

import re
from decimal import Decimal

import openpyxl
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from presupuesto.models import (
    ConceptoTarifa,
    EjecucionItem,
    Estudiante,
    Matricula,
    PeriodoAcademico,
    PresupuestoItem,
    RubroGasto,
    SemestreEstudiante,
    TipoSemestre,
)
from presupuesto.services import obtener_o_proyectar_tarifa

RUTA_EXCEL = r'C:\Users\Familia\Downloads\2026-2-Presupuesto DOCTORADO INGENIERIA.xlsx'

FILAS_RUBRO_PRESUPUESTO = [11, 12, 13, 14, 15, 16]
FILAS_RUBRO_EJECUTADO = [23, 24, 25, 26, 27, 28]

PATRON_PERIODO = re.compile(r'(\d{4})-(\d)')
INDICE_ROMANO = {'I': 1, 'II': 2, 'III': 3, 'IV': 4, 'V': 5, 'VI': 6}
TIPO_NORMAL_POR_INDICE = {
    1: TipoSemestre.NORMAL_1, 2: TipoSemestre.NORMAL_2, 3: TipoSemestre.NORMAL_3,
    4: TipoSemestre.NORMAL_4, 5: TipoSemestre.NORMAL_5, 6: TipoSemestre.NORMAL_6,
}


def _num(valor):
    if isinstance(valor, (int, float)):
        return Decimal(str(valor))
    return None


class Command(BaseCommand):
    help = 'Importa el histórico de un estudiante desde una hoja del Excel viejo, sin tocar a los demás.'

    def add_arguments(self, parser):
        parser.add_argument('hoja')
        parser.add_argument('nombre')
        parser.add_argument('--activo', action='store_true', help='Marcar el estudiante como activo (por defecto: inactivo).')

    def _obtener_periodo(self, codigo):
        anio_str, sem_str = codigo.split('-')
        anio = int(anio_str)
        orden = anio * 10 + int(sem_str)
        periodo, _ = PeriodoAcademico.objects.get_or_create(codigo=codigo, defaults={'anio': anio, 'orden': orden})
        return periodo

    def _clasificar(self, tipo_hint, anio, matricula_bruta, total_ingreso, advertencias):
        tipo, numero = tipo_hint

        if tipo == 'NORMAL':
            tipo_semestre = TIPO_NORMAL_POR_INDICE[numero]
            if total_ingreso == 0:
                advertencias.append(f'{anio} semestre {numero}: total_ingreso=0, clasificado como GRACIA (asumido).')
                return TipoSemestre.GRACIA, Decimal('0'), None
            valor_base = matricula_bruta if matricula_bruta else total_ingreso
            descuento_pct = None
            if valor_base and valor_base != total_ingreso:
                descuento_pct = ((valor_base - total_ingreso) / valor_base * 100).quantize(Decimal('0.01'))
                advertencias.append(f'{anio} semestre {numero}: descuento_egresado {descuento_pct}% (inferido).')
            return tipo_semestre, valor_base, descuento_pct

        # PRORROGA (con o sin etiqueta explícita)
        if total_ingreso == 0:
            advertencias.append(f'{anio} prórroga: total_ingreso=0, clasificado como GRACIA (asumido).')
            return TipoSemestre.GRACIA, Decimal('0'), None
        try:
            referencia = obtener_o_proyectar_tarifa(anio, ConceptoTarifa.MATRICULA).valor
        except ValueError:
            referencia = matricula_bruta or total_ingreso
        base_para_ratio = matricula_bruta if matricula_bruta else total_ingreso
        ratio = (base_para_ratio / referencia) if referencia else Decimal('0')
        descuento_pct = None
        if matricula_bruta and matricula_bruta != total_ingreso:
            descuento_pct = ((matricula_bruta - total_ingreso) / matricula_bruta * 100).quantize(Decimal('0.01'))
        if abs(ratio - Decimal('0.4')) < Decimal('0.05'):
            advertencias.append(f'{anio} prórroga: ratio {ratio:.2f} ~ 40% -> EXTENSION_ANIO_1 (descuento_egresado={descuento_pct}).')
            return TipoSemestre.EXTENSION_ANIO_1, referencia, descuento_pct
        if abs(ratio - Decimal('0.5')) < Decimal('0.05'):
            advertencias.append(f'{anio} prórroga: ratio {ratio:.2f} ~ 50% -> EXTENSION_ANIO_2_MAS (descuento_egresado={descuento_pct}).')
            return TipoSemestre.EXTENSION_ANIO_2_MAS, referencia, descuento_pct
        advertencias.append(
            f'{anio} prórroga: ratio {ratio:.2f} no calza con 40%/50% conocido — '
            'clasificado NORMAL_6 con valor_base=total_ingreso, REVISAR A MANO.'
        )
        return TipoSemestre.NORMAL_6, total_ingreso, None

    def handle(self, *args, **options):
        wb = openpyxl.load_workbook(RUTA_EXCEL, data_only=True)
        hoja = options['hoja']
        if hoja not in wb.sheetnames:
            raise CommandError(f'No existe la hoja "{hoja}". Hojas disponibles: {wb.sheetnames}')
        ws = wb[hoja]

        if Estudiante.objects.filter(nombre=options['nombre']).exists():
            raise CommandError(f'Ya existe un estudiante llamado "{options["nombre"]}" — aborto para no duplicar.')

        columnas = []
        vio_alguna_prorroga = False
        contador_prorroga = 0
        for col in range(3, ws.max_column + 1):
            etiqueta_semestre = ws.cell(row=2, column=col).value
            valor_periodo = ws.cell(row=3, column=col).value
            if not isinstance(valor_periodo, str):
                continue
            m = PATRON_PERIODO.match(valor_periodo.strip())
            if not m:
                continue
            codigo_periodo = f'{m.group(1)}-{m.group(2)}'
            etiqueta = str(etiqueta_semestre or '').strip().upper()

            if etiqueta.startswith('SEMESTRE ') and etiqueta.split()[-1] in INDICE_ROMANO:
                numeral = etiqueta.split()[-1]
                columnas.append((col, ('NORMAL', INDICE_ROMANO[numeral]), codigo_periodo))
                continue

            if etiqueta.startswith('PRORROGA'):
                contador_prorroga = int(re.search(r'\d+', etiqueta).group())
                columnas.append((col, ('PRORROGA', contador_prorroga), codigo_periodo))
                vio_alguna_prorroga = True
                continue

            # Sin etiqueta reconocible: solo la tratamos como prórroga
            # implícita si YA vimos al menos una prórroga rotulada antes Y
            # hay un valor real (bruto o neto) distinto de cero en esta
            # columna — así no se cuela una columna vacía tipo "Aplaza".
            if vio_alguna_prorroga:
                bruto = _num(ws.cell(row=4, column=col).value)
                neto = _num(ws.cell(row=6, column=col).value)
                if (bruto or neto) and (bruto or neto) != 0:
                    contador_prorroga += 1
                    columnas.append((col, ('PRORROGA', contador_prorroga), codigo_periodo))

        if not columnas:
            raise CommandError('No encontré ninguna columna reconocible (revisa filas 2 y 3 de la hoja).')

        self.stdout.write(f'Columnas detectadas: {[(c[2], c[1]) for c in columnas]}')

        advertencias = []
        resumen = []
        with transaction.atomic():
            estudiante = Estudiante.objects.create(
                nombre=options['nombre'],
                periodo_ingreso=self._obtener_periodo(columnas[0][2]),
                activo=options['activo'],
            )

            for col, tipo_hint, codigo_periodo in columnas:
                periodo = self._obtener_periodo(codigo_periodo)
                anio = periodo.anio

                matricula_bruta = _num(ws.cell(row=4, column=col).value) or Decimal('0')
                total_ingreso = _num(ws.cell(row=6, column=col).value)
                if total_ingreso is None:
                    continue

                tipo_semestre, valor_base, descuento_pct = self._clasificar(
                    tipo_hint, anio, matricula_bruta, total_ingreso, advertencias,
                )

                semestre = SemestreEstudiante.objects.create(
                    estudiante=estudiante, periodo_academico=periodo, tipo_semestre=tipo_semestre,
                )
                Matricula.objects.create(
                    semestre_estudiante=semestre,
                    valor_base=valor_base,
                    descuento_egresado=descuento_pct,
                    total_ingreso=total_ingreso,
                )

                items_presupuesto = []
                for rubro_orden, fila in zip(range(1, 7), FILAS_RUBRO_PRESUPUESTO):
                    valor = _num(ws.cell(row=fila, column=col).value)
                    if valor:
                        rubro = RubroGasto.objects.get(orden=rubro_orden)
                        PresupuestoItem.objects.create(semestre_estudiante=semestre, rubro=rubro, valor=valor)
                        items_presupuesto.append((rubro.nombre, valor))

                items_ejecutados = []
                for rubro_orden, fila in zip(range(1, 7), FILAS_RUBRO_EJECUTADO):
                    valor = _num(ws.cell(row=fila, column=col).value)
                    if valor:
                        rubro = RubroGasto.objects.get(orden=rubro_orden)
                        EjecucionItem.objects.create(semestre_estudiante=semestre, rubro=rubro, valor_ejecutado=valor)
                        items_ejecutados.append((rubro.nombre, valor))

                resumen.append({
                    'periodo': codigo_periodo, 'tipo': tipo_semestre, 'valor_base': valor_base,
                    'descuento_egresado': descuento_pct, 'total_ingreso': total_ingreso,
                    'presupuesto': items_presupuesto, 'ejecutado': items_ejecutados,
                })

        self.stdout.write('\n--- Resumen importado ---')
        for fila in resumen:
            self.stdout.write(str(fila))

        if advertencias:
            self.stdout.write('\n--- Advertencias / decisiones automáticas (revisar) ---')
            for a in advertencias:
                self.stdout.write(f'- {a}')
