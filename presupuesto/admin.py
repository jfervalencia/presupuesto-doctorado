from django.contrib import admin, messages
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from .models import (
    EjecucionItem,
    Estudiante,
    Matricula,
    PeriodoAcademico,
    PresupuestoItem,
    RubroGasto,
    SemestreEstudiante,
    TarifaAnual,
)
from .charts import construir_grafico_flujo, resumen_estadisticas
from .exports import COLUMNAS_CONSOLIDADO, COLUMNAS_FLUJO, exportar_excel, render_pdf
from .services import (
    ajustar_presupuesto_a_ejecutado,
    calcular_consolidado,
    calcular_flujo_caja,
    generar_plan_semestres,
    resolver_estudiantes_para_consolidado,
)


@admin.register(PeriodoAcademico)
class PeriodoAcademicoAdmin(admin.ModelAdmin):
    list_display = ['codigo', 'anio', 'orden', 'ver_consolidado']
    ordering = ['orden']

    def ver_consolidado(self, obj):
        url = reverse('admin:presupuesto_consolidado')
        return format_html('<a href="{}">Ver consolidado (todos los períodos)</a>', url)

    ver_consolidado.short_description = 'Consolidado'

    def get_urls(self):
        urls_propias = [
            path(
                'consolidado/',
                self.admin_site.admin_view(self.consolidado_view),
                name='presupuesto_consolidado',
            ),
            path(
                'consolidado/pdf/',
                self.admin_site.admin_view(self.consolidado_pdf_view),
                name='presupuesto_consolidado_pdf',
            ),
            path(
                'consolidado/excel/',
                self.admin_site.admin_view(self.consolidado_excel_view),
                name='presupuesto_consolidado_excel',
            ),
        ]
        return urls_propias + super().get_urls()

    def _estudiantes_filtrados(self, request):
        estudiante_ids = request.GET.getlist('estudiantes')
        cohorte_ids = request.GET.getlist('cohortes')
        return resolver_estudiantes_para_consolidado(estudiante_ids, cohorte_ids)

    def consolidado_view(self, request):
        estudiantes = self._estudiantes_filtrados(request)
        filas = calcular_consolidado(estudiantes)
        context = {
            **self.admin_site.each_context(request),
            'title': 'Consolidado',
            'filas': filas,
            'grafico': construir_grafico_flujo(filas),
            'resumen': resumen_estadisticas(filas),
            'opts': self.model._meta,
            'hay_filtro': estudiantes is not None,
            'todas_las_cohortes': PeriodoAcademico.objects.filter(estudiantes__isnull=False).distinct().order_by('orden'),
            'todos_los_estudiantes': Estudiante.objects.order_by('nombre'),
            'cohortes_seleccionadas': [int(i) for i in request.GET.getlist('cohortes')],
            'estudiantes_seleccionados': [int(i) for i in request.GET.getlist('estudiantes')],
        }
        return TemplateResponse(request, 'admin/presupuesto/consolidado.html', context)

    def consolidado_pdf_view(self, request):
        estudiantes = self._estudiantes_filtrados(request)
        filas = calcular_consolidado(estudiantes)
        return render_pdf(
            'presupuesto/pdf/consolidado_pdf.html', {'filas': filas}, 'consolidado.pdf',
        )

    def consolidado_excel_view(self, request):
        estudiantes = self._estudiantes_filtrados(request)
        filas = calcular_consolidado(estudiantes)
        return exportar_excel('Consolidado', COLUMNAS_CONSOLIDADO, filas, 'consolidado.xlsx')


@admin.register(RubroGasto)
class RubroGastoAdmin(admin.ModelAdmin):
    list_display = ['orden', 'nombre']
    ordering = ['orden']


@admin.action(description='Generar tarifa del año siguiente (según %% de incremento)')
def generar_tarifa_siguiente_anio(modeladmin, request, queryset):
    creadas = 0
    for tarifa in queryset:
        _, fue_creada = TarifaAnual.objects.get_or_create(
            anio=tarifa.anio + 1,
            concepto=tarifa.concepto,
            defaults={
                'valor': tarifa.valor_sugerido_siguiente_anio(),
                'porcentaje_incremento_sugerido': tarifa.porcentaje_incremento_sugerido,
            },
        )
        creadas += int(fue_creada)
    modeladmin.message_user(
        request,
        f'{creadas} tarifa(s) nueva(s) generada(s) para el año siguiente (edítalas si el incremento real fue distinto).',
    )


@admin.register(TarifaAnual)
class TarifaAnualAdmin(admin.ModelAdmin):
    list_display = ['anio', 'concepto', 'valor', 'porcentaje_incremento_sugerido']
    list_filter = ['anio', 'concepto']
    ordering = ['-anio', 'concepto']
    actions = [generar_tarifa_siguiente_anio]


@admin.action(description='Generar plan de 6 semestres (matrícula + presupuesto)')
def generar_plan_semestres_action(modeladmin, request, queryset):
    for estudiante in queryset:
        try:
            advertencias = generar_plan_semestres(estudiante)
        except ValueError as exc:
            modeladmin.message_user(request, f'{estudiante}: {exc}', level=messages.ERROR)
            continue
        for advertencia in advertencias:
            modeladmin.message_user(request, advertencia, level=messages.WARNING)


@admin.register(Estudiante)
class EstudianteAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'periodo_ingreso', 'activo', 'ver_flujo_caja']
    list_filter = ['activo', 'periodo_ingreso']
    search_fields = ['nombre']
    actions = [generar_plan_semestres_action]

    def ver_flujo_caja(self, obj):
        url = reverse('admin:presupuesto_estudiante_flujo_caja', args=[obj.pk])
        return format_html('<a href="{}">Ver flujo de caja</a>', url)

    ver_flujo_caja.short_description = 'Flujo de caja'

    def get_urls(self):
        urls_propias = [
            path(
                '<int:estudiante_id>/flujo-caja/',
                self.admin_site.admin_view(self.flujo_caja_view),
                name='presupuesto_estudiante_flujo_caja',
            ),
            path(
                '<int:estudiante_id>/flujo-caja/pdf/',
                self.admin_site.admin_view(self.flujo_caja_pdf_view),
                name='presupuesto_estudiante_flujo_caja_pdf',
            ),
            path(
                '<int:estudiante_id>/flujo-caja/excel/',
                self.admin_site.admin_view(self.flujo_caja_excel_view),
                name='presupuesto_estudiante_flujo_caja_excel',
            ),
        ]
        return urls_propias + super().get_urls()

    def flujo_caja_view(self, request, estudiante_id):
        estudiante = get_object_or_404(Estudiante, pk=estudiante_id)
        filas = calcular_flujo_caja(estudiante)
        context = {
            **self.admin_site.each_context(request),
            'title': f'Flujo de caja — {estudiante}',
            'estudiante': estudiante,
            'filas': filas,
            'grafico': construir_grafico_flujo(filas),
            'resumen': resumen_estadisticas(filas),
            'opts': self.model._meta,
        }
        return TemplateResponse(request, 'admin/presupuesto/flujo_caja.html', context)

    def flujo_caja_pdf_view(self, request, estudiante_id):
        estudiante = get_object_or_404(Estudiante, pk=estudiante_id)
        filas = calcular_flujo_caja(estudiante)
        return render_pdf(
            'presupuesto/pdf/flujo_caja_pdf.html',
            {'estudiante': estudiante, 'filas': filas},
            f'flujo_caja_{estudiante.nombre}.pdf',
        )

    def flujo_caja_excel_view(self, request, estudiante_id):
        estudiante = get_object_or_404(Estudiante, pk=estudiante_id)
        filas = calcular_flujo_caja(estudiante)
        return exportar_excel(
            'Flujo de caja', COLUMNAS_FLUJO, filas, f'flujo_caja_{estudiante.nombre}.xlsx',
        )

    def save_model(self, request, obj, form, change):
        es_nuevo = obj.pk is None
        super().save_model(request, obj, form, change)
        if not es_nuevo:
            return
        try:
            advertencias = generar_plan_semestres(obj)
        except ValueError as exc:
            messages.error(
                request,
                f'Estudiante creado, pero no se pudo generar el plan de semestres: {exc} '
                'Corrige las tarifas y usa la acción "Generar plan de 6 semestres" desde el listado.',
            )
            return
        messages.success(request, 'Se generó el plan de 6 semestres (matrícula y presupuesto) para este estudiante.')
        for advertencia in advertencias:
            messages.warning(request, advertencia)


class MatriculaInline(admin.StackedInline):
    model = Matricula
    extra = 0
    max_num = 1


class PresupuestoItemInline(admin.TabularInline):
    model = PresupuestoItem
    extra = 0


class EjecucionItemInline(admin.TabularInline):
    model = EjecucionItem
    extra = 0


@admin.action(description='Cerrar semestre: ajustar presupuesto a lo ejecutado')
def cerrar_semestre(modeladmin, request, queryset):
    for semestre in queryset:
        ajustar_presupuesto_a_ejecutado(semestre)
    modeladmin.message_user(request, f'Presupuesto ajustado a lo ejecutado en {queryset.count()} semestre(s).')


@admin.register(SemestreEstudiante)
class SemestreEstudianteAdmin(admin.ModelAdmin):
    list_display = [
        'estudiante', 'periodo_academico', 'tipo_semestre',
        'flujo_presupuestado', 'flujo_real',
    ]
    list_filter = ['periodo_academico', 'tipo_semestre']
    search_fields = ['estudiante__nombre']
    inlines = [MatriculaInline, PresupuestoItemInline, EjecucionItemInline]
    actions = [cerrar_semestre]

    def _fila_flujo(self, obj):
        for fila in calcular_flujo_caja(obj.estudiante):
            if fila['periodo'] == obj.periodo_academico.codigo:
                return fila
        return None

    def flujo_presupuestado(self, obj):
        fila = self._fila_flujo(obj)
        return fila['flujo_presupuestado'] if fila else None

    def flujo_real(self, obj):
        fila = self._fila_flujo(obj)
        return fila['flujo_real'] if fila else None


@admin.action(description='Recalcular total sugerido (cascada tipo semestre + mayor descuento)')
def recalcular_total_sugerido(modeladmin, request, queryset):
    for matricula in queryset:
        matricula.total_ingreso = matricula.calcular_total_sugerido()
        matricula.save(update_fields=['total_ingreso'])


@admin.register(Matricula)
class MatriculaAdmin(admin.ModelAdmin):
    list_display = ['semestre_estudiante', 'valor_base', 'descuento_beca', 'descuento_egresado', 'total_ingreso']
    list_filter = ['semestre_estudiante__periodo_academico']
    search_fields = ['semestre_estudiante__estudiante__nombre']
    actions = [recalcular_total_sugerido]
    readonly_fields = ['recalcular_link']
    fields = [
        'semestre_estudiante', 'valor_base', 'descuento_beca', 'descuento_egresado',
        'total_ingreso', 'recalcular_link',
    ]

    def recalcular_link(self, obj):
        if obj.pk is None:
            return 'Guarda primero para poder recalcular.'
        url = reverse('admin:presupuesto_matricula_recalcular', args=[obj.pk])
        return format_html(
            '<a href="{}">Recalcular total sugerido ahora</a> '
            '(aplica la cascada de tipo de semestre + el mayor descuento sobre valor_base actual, '
            'sobrescribiendo lo que haya en total_ingreso).',
            url,
        )

    recalcular_link.short_description = 'Recalcular'

    def get_urls(self):
        urls_propias = [
            path(
                '<int:matricula_id>/recalcular/',
                self.admin_site.admin_view(self.recalcular_view),
                name='presupuesto_matricula_recalcular',
            ),
        ]
        return urls_propias + super().get_urls()

    def recalcular_view(self, request, matricula_id):
        matricula = get_object_or_404(Matricula, pk=matricula_id)
        matricula.total_ingreso = matricula.calcular_total_sugerido()
        matricula.save(update_fields=['total_ingreso'])
        messages.success(request, f'Total ingreso recalculado: {matricula.total_ingreso}')
        return redirect(reverse('admin:presupuesto_matricula_change', args=[matricula_id]))


@admin.register(PresupuestoItem)
class PresupuestoItemAdmin(admin.ModelAdmin):
    list_display = ['semestre_estudiante', 'rubro', 'valor']
    list_filter = ['rubro', 'semestre_estudiante__periodo_academico']
    search_fields = ['semestre_estudiante__estudiante__nombre']


@admin.register(EjecucionItem)
class EjecucionItemAdmin(admin.ModelAdmin):
    list_display = ['semestre_estudiante', 'rubro', 'valor_ejecutado', 'fecha']
    list_filter = ['rubro', 'semestre_estudiante__periodo_academico']
    search_fields = ['semestre_estudiante__estudiante__nombre', 'nota']
