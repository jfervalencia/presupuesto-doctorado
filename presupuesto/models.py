from decimal import Decimal

from django.db import models


class PeriodoAcademico(models.Model):
    codigo = models.CharField(max_length=10, unique=True, help_text='Ej. "2024-1"')
    anio = models.PositiveIntegerField()
    orden = models.PositiveIntegerField(unique=True, help_text='Para ordenar cronológicamente los períodos.')

    class Meta:
        verbose_name = 'Período académico'
        verbose_name_plural = 'Períodos académicos'
        ordering = ['orden']

    def __str__(self):
        return self.codigo


class RubroGasto(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    orden = models.PositiveSmallIntegerField(unique=True)

    class Meta:
        verbose_name = 'Rubro de gasto'
        verbose_name_plural = 'Rubros de gasto'
        ordering = ['orden']

    def __str__(self):
        return self.nombre


class ConceptoTarifa(models.TextChoices):
    MATRICULA = 'MATRICULA', 'Matrícula base'
    HORA_PROFESOR = 'HORA_PROFESOR', 'Hora profesor visitante'
    HORA_JURADO = 'HORA_JURADO', 'Hora jurado de tesis'
    ESTANCIA = 'ESTANCIA', 'Ayuda de estancia'
    INSCRIPCION_CONGRESO = 'INSCRIPCION_CONGRESO', 'Inscripción a congreso'
    TIQUETE_CONGRESO = 'TIQUETE_CONGRESO', 'Tiquete de congreso'
    ARTICULO = 'ARTICULO', 'Publicación de artículo'
    MATERIALES_LAB = 'MATERIALES_LAB', 'Materiales de laboratorio'


class TarifaAnual(models.Model):
    anio = models.PositiveIntegerField()
    concepto = models.CharField(max_length=30, choices=ConceptoTarifa.choices)
    valor = models.DecimalField(max_digits=12, decimal_places=0)
    porcentaje_incremento_sugerido = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('4.8'),
        help_text='% sugerido para calcular el valor del año siguiente sobre este.',
    )

    class Meta:
        verbose_name = 'Tarifa anual'
        verbose_name_plural = 'Tarifas anuales'
        ordering = ['-anio', 'concepto']
        unique_together = [('anio', 'concepto')]

    def __str__(self):
        return f'{self.get_concepto_display()} {self.anio}: {self.valor}'

    def valor_sugerido_siguiente_anio(self):
        incremento = Decimal('1') + (self.porcentaje_incremento_sugerido / Decimal('100'))
        return (self.valor * incremento).quantize(Decimal('1'))


class Estudiante(models.Model):
    nombre = models.CharField(max_length=200)
    periodo_ingreso = models.ForeignKey(PeriodoAcademico, on_delete=models.PROTECT, related_name='estudiantes')
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Estudiante'
        verbose_name_plural = 'Estudiantes'
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class TipoSemestre(models.TextChoices):
    NORMAL_1 = 'NORMAL_1', 'Semestre 1 (normal)'
    NORMAL_2 = 'NORMAL_2', 'Semestre 2 (normal)'
    NORMAL_3 = 'NORMAL_3', 'Semestre 3 (normal)'
    NORMAL_4 = 'NORMAL_4', 'Semestre 4 (normal)'
    NORMAL_5 = 'NORMAL_5', 'Semestre 5 (normal)'
    NORMAL_6 = 'NORMAL_6', 'Semestre 6 (normal)'
    GRACIA = 'GRACIA', 'Semestre de gracia'
    EXTENSION_ANIO_1 = 'EXTENSION_ANIO_1', 'Extensión - año 1'
    EXTENSION_ANIO_2_MAS = 'EXTENSION_ANIO_2_MAS', 'Extensión - año 2 o más'


# % del valor base de matrícula que se paga según el tipo de semestre.
PORCENTAJE_PAGO_POR_TIPO = {
    TipoSemestre.NORMAL_1: Decimal('100'),
    TipoSemestre.NORMAL_2: Decimal('100'),
    TipoSemestre.NORMAL_3: Decimal('100'),
    TipoSemestre.NORMAL_4: Decimal('100'),
    TipoSemestre.NORMAL_5: Decimal('100'),
    TipoSemestre.NORMAL_6: Decimal('100'),
    TipoSemestre.GRACIA: Decimal('0'),
    TipoSemestre.EXTENSION_ANIO_1: Decimal('40'),
    TipoSemestre.EXTENSION_ANIO_2_MAS: Decimal('50'),
}


class SemestreEstudiante(models.Model):
    estudiante = models.ForeignKey(Estudiante, on_delete=models.CASCADE, related_name='semestres')
    periodo_academico = models.ForeignKey(PeriodoAcademico, on_delete=models.PROTECT, related_name='semestres_estudiante')
    tipo_semestre = models.CharField(max_length=25, choices=TipoSemestre.choices)

    class Meta:
        verbose_name = 'Semestre de estudiante'
        verbose_name_plural = 'Semestres de estudiante'
        unique_together = [('estudiante', 'periodo_academico')]
        ordering = ['estudiante', 'periodo_academico__orden']

    def __str__(self):
        return f'{self.estudiante} — {self.periodo_academico}'

    @property
    def porcentaje_pago(self):
        return PORCENTAJE_PAGO_POR_TIPO[self.tipo_semestre]


class Matricula(models.Model):
    semestre_estudiante = models.OneToOneField(SemestreEstudiante, on_delete=models.CASCADE, related_name='matricula')
    valor_base = models.DecimalField(max_digits=12, decimal_places=0, help_text='Tarifa de matrícula vigente para el período/cohorte.')
    descuento_beca = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True, help_text='% de descuento por beca, si aplica.',
    )
    descuento_egresado = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True, help_text='% de descuento por egresado, si aplica.',
    )
    total_ingreso = models.DecimalField(
        max_digits=12, decimal_places=0, null=True, blank=True,
        help_text='Resultado final del cálculo. Editable a mano si el cálculo no cubre el caso particular.',
    )

    class Meta:
        verbose_name = 'Matrícula'
        verbose_name_plural = 'Matrículas'

    CAMPOS_QUE_AFECTAN_CALCULO = ('valor_base', 'descuento_beca', 'descuento_egresado')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._valores_al_cargar = {
            campo: getattr(self, campo) for campo in (*self.CAMPOS_QUE_AFECTAN_CALCULO, 'total_ingreso')
        }

    def __str__(self):
        return f'Matrícula — {self.semestre_estudiante}'

    def calcular_total_sugerido(self):
        """Aplica en cascada el % de pago del tipo de semestre y, sobre ese
        valor, el mayor entre el descuento de beca y el de egresado (no se
        combinan entre sí: solo el más favorable de los dos aplica)."""
        valor = self.valor_base * self.semestre_estudiante.porcentaje_pago / Decimal('100')
        descuento_mayor = max(self.descuento_beca or Decimal('0'), self.descuento_egresado or Decimal('0'))
        valor = valor * (Decimal('100') - descuento_mayor) / Decimal('100')
        return valor.quantize(Decimal('1'))

    def save(self, *args, **kwargs):
        """total_ingreso se recalcula solo cuando hace falta: si está vacío,
        o si cambió alguno de sus insumos (valor_base/descuentos) y la
        persona NO tocó total_ingreso en esa misma edición (en cuyo caso se
        respeta su valor manual)."""
        cambiaron_insumos = any(
            getattr(self, campo) != self._valores_al_cargar[campo] for campo in self.CAMPOS_QUE_AFECTAN_CALCULO
        )
        total_editado_a_mano = self.total_ingreso != self._valores_al_cargar['total_ingreso']
        if self.total_ingreso is None or (cambiaron_insumos and not total_editado_a_mano):
            self.total_ingreso = self.calcular_total_sugerido()
        super().save(*args, **kwargs)
        self._valores_al_cargar = {
            campo: getattr(self, campo) for campo in (*self.CAMPOS_QUE_AFECTAN_CALCULO, 'total_ingreso')
        }


class PresupuestoItem(models.Model):
    semestre_estudiante = models.ForeignKey(SemestreEstudiante, on_delete=models.CASCADE, related_name='presupuesto_items')
    rubro = models.ForeignKey(RubroGasto, on_delete=models.PROTECT, related_name='presupuesto_items')
    valor = models.DecimalField(max_digits=12, decimal_places=0)

    class Meta:
        verbose_name = 'Ítem de presupuesto'
        verbose_name_plural = 'Ítems de presupuesto'
        ordering = ['semestre_estudiante', 'rubro__orden']

    def __str__(self):
        return f'{self.rubro} — {self.semestre_estudiante} — {self.valor}'


class EjecucionItem(models.Model):
    semestre_estudiante = models.ForeignKey(SemestreEstudiante, on_delete=models.CASCADE, related_name='ejecucion_items')
    rubro = models.ForeignKey(RubroGasto, on_delete=models.PROTECT, related_name='ejecucion_items')
    valor_ejecutado = models.DecimalField(max_digits=12, decimal_places=0)
    fecha = models.DateField(null=True, blank=True)
    nota = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Ítem de ejecución'
        verbose_name_plural = 'Ítems de ejecución'
        ordering = ['semestre_estudiante', 'rubro__orden']

    def __str__(self):
        return f'{self.rubro} — {self.semestre_estudiante} — {self.valor_ejecutado}'
