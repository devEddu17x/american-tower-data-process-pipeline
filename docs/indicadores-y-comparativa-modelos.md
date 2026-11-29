# Indicadores de Consumo y Comparativa Final de Modelos

Documento de cierre formal del **Objetivo Específico 3** para **American Tower del Perú S.A.C.**: define la matriz oficial de indicadores de consumo (definición, fórmula, periodicidad y responsable de decisión), los criterios de suficiencia y estabilidad de la preselección territorial, y la comparativa auditada de los cuatro modelos productivos en Spark MLlib.

---

## 1. Matriz de Indicadores de Consumo (Objetivo Específico 3)

| ID | Indicador de consumo | Definición operativa y fórmula | Fuente Gold / Consumo | Periodicidad | Responsable de decisión | Acción que respalda |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **KPI-1** | **Velocidad proyectada distrital ($\hat{v}_{t+1}$)** | Velocidad media de descarga móvil pronosticada para el trimestre siguiente (`pred_descarga_mbps`, en Mbps) y su variación esperada frente al último trimestre observado ($\Delta = \hat{v}_{t+1} - v_t$). | `gold.predicciones_modelos` (QuickSight `DIRECT_QUERY` + Web SageMaker) | Trimestral (al cierre de Ookla) + bajo demanda en simulador web | **Jefatura de Desarrollo de Negocios** | Detectar distritos con rezago proyectado de desempeño móvil para estructurar propuestas comerciales de coubicación a operadoras. |
| **KPI-2** | **Índice de Preselección Territorial** | Puntaje compuesto (0–100) ponderado por brecha de velocidad proyectada (40 %), concentración poblacional WorldPop 2020 (35 %) y brecha de cobertura 4G declarada OSIPTEL (25 %). Solo se asigna a distritos con suficiencia mínima (`tests >= 10` y `teselas_observadas >= 2`); el resto permanece en `NULL`. | `gold.predicciones_modelos` + `gold.contexto_territorial` | Trimestral | **Jefatura de Desarrollo de Sitios** | Ordenar el Top 50 de distritos candidatos a estudios de prefactibilidad y prospección de predios antes de comprometer CAPEX. |
| **KPI-3** | **Tasa de Punto Ciego Territorial OSIPTEL** | Proporción de distritos del universo nacional (1,890) sin centros poblados con cobertura 4G declarada en el corte OSIPTEL (`COUNT(ubigeo WHERE centros_en_reporte IS NULL) / 1890`). Línea base auditada: **12.0 %** (227 distritos). | `gold.contexto_territorial` (QuickSight SPICE) | Semestral / por corte oficial OSIPTEL | **Jefatura de Desarrollo de Sitios** | Identificar zonas sin infraestructura declarada pero con población y telemetría activa para evitar sesgo reactivo en prospección. |
| **KPI-4** | **Cobertura de Suficiencia Telemetrica** | Porcentaje de distritos con evidencia estadística suficiente en el trimestre vigente (`COUNT(ubigeo WHERE tests >= 10 AND teselas_observadas >= 2) / 1890`) y volumen total de pruebas (`SUM(tests)`). | `gold.panel_distrital` (QuickSight SPICE + Ingesta Incremental) | Trimestral (actualización automática vía Lambda + EMR) | **Analítica / Desarrollo de Sitios** | Auditar la confiabilidad de las señales antes de aprobar recomendaciones de inversión y validar la entrada de nuevos trimestres incrementales (`2026-T2`, `2026-T3`). |

---

## 2. Criterios de Suficiencia y Estabilidad de la Priorización

- **Regla de suficiencia de datos:** un distrito solo recibe `indice_prioridad` numérico cuando registra al menos **10 pruebas** (`tests >= 10`) y **2 teselas observadas** (`teselas_observadas >= 2`) en el trimestre de origen (`2026-T1`). Los distritos por debajo de ese umbral reciben predicción de velocidad pero `indice_prioridad = NULL`, evitando que distritos con 1 o 2 mediciones aisladas distorsionen el Top 50.
- **Validación de estabilidad antes de prefactibilidad:**
  - **Estabilidad temporal (`2025-T4` vs. `2026-T1`):** se mantiene entre **70 % y 72 %** de coincidencia en el Top 50 (correlación de Spearman entre **0.80 y 0.92** sobre distritos comunes), confirmando que la cartera prioritaria no cambia abruptamente de un trimestre a otro.
  - **Sensibilidad de pesos ($\pm 10 \%$ sobre velocidad, población y cobertura):** la coincidencia del Top 50 se sostiene entre **80 % y 94 %** (Spearman **0.94 – 0.99**), demostrando robustez frente a ajustes de criterio del área de negocio.

---

## 3. Comparativa Auditada de los 4 Modelos Spark MLlib (Prueba Cronológica 2024)

Todos los modelos se evaluaron bajo la misma partición cronológica estricta (**Entrenamiento `2020–2022`**, **Validación `2023`**, **Prueba `2024`**) sobre pares consecutivos $t \rightarrow t+1$, contrastados contra **Persistencia** y **Regresión Lineal Simple** (`05`).

### 3.1. Universo completo de prueba 2024 ($n = 5,666$ pares)

| Modelo | Libreta | MAE (Mbps) | RMSE (Mbps) | Sesgo (Mbps) | $R^2$ | Mejora RMSE vs. Persistencia |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| *Persistencia (referencia)* | `05` | 14.65 | 23.64 | -1.49 | -0.4802 | — |
| *Regresión lineal simple (base)* | `05` | 13.03 | 20.22 | -7.68 | -0.0829 | -14.5 % |
| **GBTRegressor + Duan** | `06` | **11.94** | **19.17** | -2.63 | **+0.0275** | **-18.9 %** |
| **Elastic Net** | `09` | 12.14 | 19.43 | **-0.44** | +0.0003 | -17.8 % |
| **Huber + L2 + Interacciones** | `08` | 12.18 | 19.92 | -2.93 | -0.0501 | -15.8 % |
| **GLM Gamma + offset** | `07` | 12.30 | 19.41 | -6.67 | +0.0026 | -17.9 % |

### 3.2. Segmento operativo con suficiencia (`tests >= 10`, $n = 3,990$ pares)

| Modelo | Libreta | MAE (Mbps) | RMSE (Mbps) | Sesgo (Mbps) | $R^2$ | Sensibilidad pesos Top 50 |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| *Persistencia (referencia)* | `05` | 11.44 | 16.73 | -1.94 | -0.1737 | — |
| **Elastic Net** | `09` | **9.76** | **14.39** | **-0.30** | **+0.1316** | 80 % – 90 % (Spearman 0.94 – 0.98) |
| **Huber + L2 + Interacciones** | `08` | **9.76** | 14.69 | -2.45 | +0.0951 | 82 % – 90 % (Spearman ~0.80 temp.) |
| **GBTRegressor + Duan** | `06` | 9.98 | 14.77 | -0.77 | +0.0845 | 86 % – 94 % (Spearman 0.95 – 0.99) |
| **GLM Gamma + offset** | `07` | 10.55 | 15.61 | -6.52 | -0.0223 | 82 % – 94 % (Spearman 0.94 – 0.99) |

### 3.3. Lectura ejecutiva y criterio de selección
- Los **cuatro modelos** superan de forma consistente a la Persistencia y a la Regresión Lineal Simple (reducción de RMSE de **15.8 % a 18.9 %** en prueba global).
- **GBTRegressor + Duan (`06`)** obtiene el menor error global (`MAE 11.94`, `RMSE 19.17`) y la mayor estabilidad ante variaciones de pesos (`86 % – 94 %`).
- **Elastic Net (`09`)** alcanza el mejor desempeño en el segmento con suficiencia operativa (`MAE 9.76`, `RMSE 14.39`, `sesgo -0.30 Mbps`, `$R^2 = +0.1316$`), empatado en MAE con **Huber + L2 (`08`)**.
- En consumo productivo, los cuatro modelos coexisten en `gold.predicciones_modelos` (QuickSight) y en el endpoint **SageMaker Serverless** (simulador web en CloudFront), permitiendo contrastar consensos en el Top 50 antes de aprobar estudios de campo.
