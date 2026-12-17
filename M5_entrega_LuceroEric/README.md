# Módulo 5 — Entrega M5_entrega_LuceroEric

## Contexto

- **Objetivo del estado del arte:** Compare metaheuristic approaches to personnel scheduling and identify research gaps
- **Alcance:** Personnel and staff scheduling/rostering, 2022–2027, peer-reviewed journal and conference papers
- **Principio de organización:** hybrid: one section per theme and, within each theme, compare methods or setups
- **Corpus:** 71 artículos que cumplen `discriminador.txt` (Does the study use a metaheuristic algorithm (e.g. genetic algorithm, tabu search, simulated annealing)?=YES: 129 → Does the study address personnel scheduling, rostering or timetabling?=YES: 124 → Does the study report a computational experiment on benchmark or real-world instances?=YES: 71 → Is the study a literature review, book chapter or survey?=NO: 71).
- **Modelo:** `deepseek-r1:14b` en local con Ollama (temperature 0, seed 42).
- **Borrador:** 1255 palabras, 5 secciones, 15 claims (15 SUPPORTED).

## Cómo se ejecutó

Con la herramienta `biblio-llm` (equivale a `resumir_articulos_ollama.py` para la fase A y a las plantillas 7.1–7.5 para la fase B):

```bash
biblio-llm analyze runs/2026-12-16_001619_clasificacion-results/articulos_clasificado_abstract.xlsx --pdfs /Users/ericlucero/Documents/Academic/00-Papers/_Ready/sota --discriminador discriminador.txt --preguntas clasificador_articulo.txt
biblio-llm sota runs/2026-12-16_235537_analisis-articulos-clasificado-abstract --objetivo 'Compare metaheuristic approaches to personnel scheduling and identify research gaps' --alcance 'Personnel and staff scheduling/rostering, 2022–2027, peer-reviewed journal and conference papers' --estructura hibrido --entrega M5_entrega_LuceroEric
```

1. **Fase A** (`analyze`): filtro con `discriminador.txt` sobre la salida del Módulo 4; PDF de cada artículo (primeras 10 páginas, máx. 15000 caracteres) y preguntas abiertas de `clasificador_articulo.txt` → `articulos_clasificacion_final.xlsx`.
2. **Metadatos** (paso 1): consultados en Crossref por DOI; nunca generados por el modelo → `metadata.csv`.
3. **Fichas** (paso 2): 0 reutilizadas del Módulo 4, el resto extraídas del abstract; enriquecidas con las respuestas sobre el texto completo.
4. **Outline (7.1) → claims (7.2) → secciones (7.3)**: salidas forzadas por JSON Schema y comprobadas con código (IDs existentes, una cita por párrafo, párrafos por sección).
5. **Verificación (7.4)** + nueva redacción de las secciones con problemas + segunda verificación → `issues.md`.
6. **Bibliografía APA (7.5)** formateada con código desde `metadata.csv`: no puede inventar datos. En el borrador las citas van por ID `[Pxx]`.

## Checklist (comprobado automáticamente)

- [x] La estructura (outline) coincide con el borrador final.
- [x] Cada claim importante está soportado por IDs [Pxx].
- [x] Ningún claim UNSUPPORTED se coló como afirmación fuerte.
- [x] Todos los IDs citados aparecen en la bibliografía.
- [ ] La bibliografía se generó desde metadatos reales, sin inventar (hay campos marcados [MISSING]).
- [ ] El texto compara enfoques; no es un párrafo por paper.
- [x] Transiciones y mini-conclusiones por sección (según el verificador).
- [x] Introducción 1–2 párrafos, secciones principales 3–6, síntesis 1–2.
- [ ] Hay síntesis final con patrones y al menos 1–2 vacíos razonables (revisa la última sección). — *no comprobado*
- [ ] Longitud 600–1200 palabras (1255).

## Avisos

- 71 artículos: la guía recomienda 6–10 (máx. 15); con tantos, el borrador de 600–1200 palabras citará cada uno muy poco
- P05: Crossref no respondió para 10.16381/j.cnki.issn1003-207x.2025.0222: 404 Client Error: Not Found for url: https://api.crossref.org/works/10.16381/j.cnki.issn1003-207x.2025.0222
- P05: faltan authors, venue
- P23: Crossref no respondió para 10.11916/j.issn.1005-9113.23006: 404 Client Error: Not Found for url: https://api.crossref.org/works/10.11916/j.issn.1005-9113.23006
- P23: faltan authors, venue
- P26: sin DOI; completa a mano sus metadatos en metadata.csv y vuelve a ejecutar con --metadata
- P26: faltan authors, venue
- P30: Crossref no respondió para 10.3963/j.issn.2095-3844.2023.04.001: 404 Client Error: Not Found for url: https://api.crossref.org/works/10.3963/j.issn.2095-3844.2023.04.001
- P30: faltan authors, venue
- P41: Crossref no respondió para 10.16182/j.issn1004731x.joss.21-0273: 404 Client Error: Not Found for url: https://api.crossref.org/works/10.16182/j.issn1004731x.joss.21-0273
- P41: faltan authors, venue
- P42: Crossref no respondió para 10.12011/setp2020-0065: 404 Client Error: Not Found for url: https://api.crossref.org/works/10.12011/setp2020-0065
- P42: faltan authors, venue
- P46: sin DOI; completa a mano sus metadatos en metadata.csv y vuelve a ejecutar con --metadata
- P46: faltan authors, venue
- P56: sin DOI; completa a mano sus metadatos en metadata.csv y vuelve a ejecutar con --metadata
- P56: faltan authors, venue
- P60: sin DOI; completa a mano sus metadatos en metadata.csv y vuelve a ejecutar con --metadata
- P60: faltan authors, venue
- P71: Crossref no respondió para 10.48550/arxiv.2301.03382: 404 Client Error: Not Found for url: https://api.crossref.org/works/10.48550/arxiv.2301.03382
- P71: faltan authors, venue

## Rúbrica (dónde se ve cada punto)

| Puntos | Criterio | Archivo |
|---|---|---|
| 2 | Estructura clara y comparativa | `outline.md` |
| 3 | Claims respaldados, citas por ID correctas | `claims.json`, `borrador.md` |
| 2 | Coherencia: transiciones, mini-conclusiones, sin catálogo | `borrador.md` |
| 2 | Bibliografía desde metadatos y consistente con las citas | `metadata.csv`, `references_APA.txt` |
| 1 | Proceso documentado | `issues.md`, este README |

## Decisiones

- Estructura hibrido: *(explica aquí por qué)*.
- Bibliografía en APA 7. Los títulos se mantienen como en Crossref (no se fuerza *sentence case* para no romper nombres propios ni siglas).
- *(añade aquí otras decisiones o correcciones manuales)*

## Empaquetar

```bash
zip -r M5_entrega_LuceroEric.zip M5_entrega_LuceroEric
```
