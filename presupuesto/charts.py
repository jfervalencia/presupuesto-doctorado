"""Construcción del gráfico SVG de flujo de caja y las tarjetas de resumen,
a partir de las mismas `filas` que ya usan las plantillas de reporte y las
exportaciones a PDF/Excel."""

from decimal import Decimal

ANCHO = 860
ALTO = 220
PAD_IZQ = 70
PAD_DER = 20
PAD_SUP = 20
PAD_INF = 34


def resumen_estadisticas(filas):
    if not filas:
        return None
    return {
        'total_ingreso': sum((f['total_ingreso'] for f in filas), Decimal('0')),
        'total_presupuesto': sum((f['total_presupuesto'] for f in filas), Decimal('0')),
        'total_ejecutado': sum((f['total_ejecutado'] for f in filas), Decimal('0')),
        'flujo_presupuestado_final': filas[-1]['flujo_presupuestado'],
        'flujo_real_final': filas[-1]['flujo_real'],
    }


def construir_grafico_flujo(filas):
    if not filas:
        return None

    presupuestado = [f['flujo_presupuestado'] for f in filas]
    real = [f['flujo_real'] for f in filas]
    periodos = [f['periodo'] for f in filas]
    n = len(filas)

    minimo = min(Decimal('0'), *presupuestado, *real)
    maximo = max(Decimal('0'), *presupuestado, *real)
    if maximo == minimo:
        maximo = minimo + Decimal('1')

    ancho_plot = ANCHO - PAD_IZQ - PAD_DER
    alto_plot = ALTO - PAD_SUP - PAD_INF
    paso_x = ancho_plot / (n - 1) if n > 1 else 0

    def x_de(indice):
        return PAD_IZQ + indice * paso_x

    def y_de(valor):
        proporcion = float((valor - minimo) / (maximo - minimo))
        return PAD_SUP + alto_plot - proporcion * alto_plot

    def puntos(serie):
        return ' '.join(f'{x_de(i):.1f},{y_de(v):.1f}' for i, v in enumerate(serie))

    zancada_etiquetas = max(1, -(-n // 8))  # techo(n/8): no más de ~8 etiquetas en el eje x
    etiquetas_x = [
        {'x': x_de(i), 'texto': periodo}
        for i, periodo in enumerate(periodos)
        if i % zancada_etiquetas == 0 or i == n - 1
    ]

    return {
        'ancho': ANCHO,
        'alto': ALTO,
        'pad_izq': PAD_IZQ,
        'puntos_presupuestado': puntos(presupuestado),
        'puntos_real': puntos(real),
        'y_cero': round(y_de(Decimal('0')), 1),
        'etiquetas_x': etiquetas_x,
        'final_presupuestado': {'x': round(x_de(n - 1), 1), 'y': round(y_de(presupuestado[-1]), 1)},
        'final_real': {'x': round(x_de(n - 1), 1), 'y': round(y_de(real[-1]), 1)},
        'puntos_dibujo': [
            {
                'x': round(x_de(i), 1),
                'y_presupuestado': round(y_de(p), 1),
                'y_real': round(y_de(r), 1),
                'periodo': periodo,
                'presupuestado': p,
                'real': r,
            }
            for i, (p, r, periodo) in enumerate(zip(presupuestado, real, periodos))
        ],
    }
