# biblio-llm

Herramientas bibliográficas con un **LLM local** (Ollama + `deepseek-r1:14b`). Cubre los pasos de un estado del arte, de la búsqueda al borrador:

| Comando | Para qué | Produce |
|---|---|---|
| `run` | Preparar la búsqueda a partir de un tema (plantillas A, B, C) | `tabla_keywords.md`, `ficha_tema.json`, `plan_sota.json` |
| `classify` | Cribar abstracts con preguntas YES/NO | `articulos_clasificado_abstract.xlsx` (+ `.csv`) |
| `extract` | Fichas por artículo, temas, vacíos, matriz y síntesis (entrega del Módulo 4) | `fichas/`, `tabla_comparativa.md` (+ `.csv`), `matriz_cobertura.md`, `sintesis.md` |
| `analyze` | Filtrar con un discriminador y preguntar al texto completo de los PDFs (Módulo 5, fase A) | `articulos_clasificacion_final.xlsx` (+ `.csv`) |
| `sota` | Outline, claims, borrador con citas, verificación y bibliografía APA (Módulo 5, fase B) | `outline.md`, `claims.json`, `borrador.md`, `references_APA.txt`, `issues.md` |

Las salidas JSON están **forzadas por un JSON Schema** (salidas estructuradas de Ollama) y se validan con código al terminar. Cada ejecución va a su propia carpeta de `runs/`: **nunca se sobrescribe una ejecución anterior**.

## Requisitos

- [Ollama](https://ollama.com) instalado y en marcha (con la app abierta, o `ollama serve`).
- El modelo descargado: `ollama pull deepseek-r1:14b` (unos 9 GB).

## Inicio rápido

```bash
make setup
cp -n .env.example .env
uv run biblio-llm check
```

| Comando | Qué hace |
|---|---|
| `check` | Comprueba que Ollama responde, que el modelo está instalado y que existen las plantillas. |
| `run --tema "…" [--idioma] [--audiencia] [--only a,b,c] [--think/--no-think]` | Ejecuta las plantillas A, B y C. |
| `validate runs/<carpeta>` | Vuelve a validar un run de `run` y reescribe su `verificacion.md`. |
| `classify ARCHIVO [--preguntas] [--limit N] [--formato] [--think/--no-think]` | Clasifica cada abstract con cada pregunta YES/NO. |
| `extract ARCHIVO [--si COLUMNA] [--limit N] [--idioma] [--sin-verificador] [--sin-grupos] [--entrega CARPETA] [--clasificador] [--tema] [--think/--no-think]` | Fichas, tabla, temas, vacíos, matriz y síntesis. |
| `analyze ARCHIVO --pdfs CARPETA [--discriminador] [--preguntas] [--max-paginas] [--max-caracteres] [--limit N] [--think/--no-think]` | Discriminador + preguntas abiertas sobre el texto completo. |
| `sota RUN_ANALYZE --objetivo "…" [--alcance "…"] [--estructura] [--fichas] [--metadata] [--sin-crossref] [--entrega CARPETA] [--think/--no-think]` | Borrador del estado del arte con citas `[Pxx]` y APA. |

`ARCHIVO` es un Excel (`.xlsx`) o un CSV con, al menos, una columna de abstract.

## Flujo de trabajo

```mermaid
flowchart TD
    tema(["Tema de investigación"]) --> run["<b>run</b><br/>plantillas A, B, C"]
    run -->|"tabla_keywords.md → terminos.csv"| busqueda["<b>biblio-search</b> search + merge<br/>Scopus, PubMed, Crossref, arXiv"]
    busqueda -->|"merged.csv (sin duplicados)"| classify["<b>classify</b><br/>preguntas YES/NO sobre el abstract<br/>clasificador.txt"]
    classify -->|"articulos_clasificado_abstract.xlsx / .csv"| revisar{"¿Cuántos pasan?<br/>¿Cuántos SKIPPED / Error?"}
    revisar -->|"muy pocos o demasiados"| refinar["Refinar búsqueda o preguntas"]
    refinar -.-> busqueda
    refinar -.-> classify
    revisar -->|"selección razonable"| extract["<b>extract</b> --si PREGUNTA<br/>fichas, tabla, temas, vacíos, síntesis"]
    extract -->|"--entrega M4_entrega_…"| m4[/"Entrega Módulo 4"/]
    revisar -.->|"opcional"| manual["Columna <i>Revisado</i><br/>marcada a mano"]
    manual -.->|"Revisado=YES"| analyze
    revisar -->|"discriminador.txt"| analyze["<b>analyze</b> --pdfs CARPETA<br/>preguntas abiertas sobre el texto completo<br/>clasificador_articulo.txt"]
    pdfs[("PDFs")] --> analyze
    analyze -->|"articulos_clasificacion_final.xlsx / .csv"| sota["<b>sota</b> --objetivo<br/>metadatos (Crossref) → fichas → outline → claims<br/>→ secciones → verificador → correcciones → APA"]
    extract -.->|"--fichas (se reutilizan)"| sota
    sota -->|"--entrega M5_entrega_…"| m5[/"Entrega Módulo 5"/]
```

Cada comando escribe en su propia carpeta de `runs/` (`AAAA-MM-DD_HHMMSS_<comando>-<entrada>`), con `meta.json`, los prompts y las salidas. Las flechas discontinuas son pasos opcionales o de vuelta atrás.

**Selección manual (opcional):** el discriminador acepta cualquier columna del Excel. Si añades una columna `Revisado` con `YES` en los artículos que eliges, basta con `Revisado=YES` en `discriminador.txt` para que `analyze` trabaje solo con ellos.

Ejemplo completo:

```bash
# 1. Plantillas A, B y C a partir del tema
uv run biblio-llm run \
  --tema "Personnel scheduling or timetabling using metaheuristic algorithms" \
  --idioma english \
  --audiencia "PhD students and research personnel"

# 2. Búsqueda con biblio-search (en SU carpeta; ver "Búsqueda de artículos")
cd ~/ruta/a/biblio-search
uv run biblio-search check-config                     # credenciales y acceso (VPN para Scopus)
uv run biblio-search translate terminos.csv --from-year 2015 --to-year 2025
uv run biblio-search search terminos.csv --from-year 2015 --to-year 2025
uv run biblio-search merge searches/<fecha>_* --out merged/final   # une búsquedas y quita duplicados
cp merged/final/merged.csv ~/ruta/a/biblio_llm/plantillas/papers.csv
cd ~/ruta/a/biblio_llm

# 2b. Cribado YES/NO (primero una prueba con 3 artículos)
uv run biblio-llm classify plantillas/papers.csv --preguntas plantillas/clasificador.txt --limit 3 --no-think
uv run biblio-llm classify plantillas/papers.csv --preguntas plantillas/clasificador.txt --no-think

# 3. Extracción de todos los artículos y entrega del Módulo 4
uv run biblio-llm extract plantillas/papers.csv \
  --clasificador plantillas/clasificador.txt \
  --tema "Personnel scheduling or timetabling using metaheuristic algorithms" \
  --entrega M4_entrega_LuceroEric

# 3 (alternativa). Solo los artículos que respondieron YES en classify
uv run biblio-llm extract runs/<fecha>_clasificacion-papers/articulos_clasificado_abstract.xlsx \
  --si "Does the paper use a metaheuristic algorithm?"

# 4. Módulo 5, fase A: lista de PDFs necesarios (carpeta vacía: no llama al modelo)
uv run biblio-llm analyze runs/<fecha>_clasificacion-papers/articulos_clasificado_abstract.xlsx \
  --pdfs ~/Papers/m5 --discriminador discriminador.txt --preguntas clasificador_articulo.txt

# 5. Descarga esos PDFs en ~/Papers/m5 (cualquier nombre) y repite el paso 4

# 6. Módulo 5, fase B: borrador del estado del arte y entrega
uv run biblio-llm sota runs/<fecha>_analisis-articulos-clasificado-abstract \
  --objetivo "Compare metaheuristic approaches to personnel scheduling and identify gaps" \
  --alcance "Nurse and staff rostering in hospitals, 2015–2025, peer-reviewed" \
  --fichas M4_entrega_LuceroEric/fichas \
  --entrega M5_entrega_LuceroEric
```

El caso completo del Módulo 5, paso a paso, está en [Módulo 5: ejemplo de ejecución](#módulo-5-ejemplo-de-ejecución).

## Plantillas A, B y C (`run`)

| Plantilla | Produce | Archivo |
|---|---|---|
| A | 15 palabras clave en tres grupos: núcleo, sinónimos y exclusiones | `tabla_keywords.md` |
| B | Ficha del tema: objetivo, alcance, subpreguntas, palabras clave, riesgos | `ficha_tema.json` |
| C | Plan de un mini estado del arte: título, resumen, secciones, criterios | `plan_sota.json` |

```
runs/2026-10-22_153012_personnel-scheduling-or-timetabling-using-metaheur/
├── meta.json                  parámetros, modelo + digest, versión de Ollama, opciones, tiempos y tokens
├── verificacion.md            PASS/FAIL de cada salida
├── a_keywords/
│   ├── prompt.txt             mensajes de sistema y de usuario enviados, exactos
│   ├── razonamiento.txt       lo que el modelo "pensó" (si THINK=true)
│   ├── respuesta.json         JSON devuelto por el modelo
│   ├── respuesta_cruda.json   respuesta completa de la API de Ollama
│   └── tabla_keywords.md      salida final
├── b_ficha/   (… ficha_tema.json)
└── c_sota/    (… plan_sota.json)
```

Si una plantilla falla, las demás siguen. El error queda en `meta.json`, y lo que devolvió el modelo, en `respuesta.txt`.

## Búsqueda de artículos (`biblio-search`)

Entre `run` y `classify` hace falta un corpus: un CSV con, al menos, título y abstract de cada artículo. Lo genera **biblio-search**, un proyecto aparte (otra carpeta, su propio `uv` y su propio `.env`) que busca en Scopus, PubMed, Crossref y arXiv, quita duplicados y guarda un informe reproducible. También vale un export manual de Scopus o PubMed: `classify` acepta cualquier CSV o Excel con columna de abstract.

**1. Pasar las palabras clave de la plantilla A a una tabla de términos.** `tabla_keywords.md` tiene tres grupos; cada fila de la tabla es un *concepto* cuyos términos se unen con OR, y los conceptos se unen con AND:

| Grupo de `tabla_keywords.md` | En la tabla de términos |
|---|---|
| núcleo | Una fila por idea central (p. ej. el problema y el método), operador `AND` |
| sinónimos | Se añaden a la fila de su idea, separados por `;` |
| exclusiones | Una fila con operador `NOT` |

```csv
concepto,terminos,campo,operador
problema,personnel scheduling; staff scheduling; nurse rostering; employee timetabling; shift scheduling,title_abstract,AND
metodo,metaheuristic*; genetic algorithm*; simulated annealing; tabu search; variable neighborhood search; variable neighbourhood search,title_abstract,AND
exclusion,review; survey,title,NOT
```

- `terminos`: separados por `;`; las frases se buscan como frase y `*` al final trunca (arXiv no lo admite: lo quita y avisa).
- `campo`: `title`, `title_abstract` (por defecto; en Scopus incluye keywords) o `all`.
- `operador`: `AND` (por defecto) o `NOT`. Acepta CSV con `,` o `;` (Excel en español).

**2. Buscar** (desde la carpeta de biblio-search):

```bash
uv run biblio-search check-config                    # ¿hay acceso a cada fuente?
uv run biblio-search translate terminos.csv --from-year 2015 --to-year 2025   # revisa las consultas; no busca
uv run biblio-search search terminos.csv --from-year 2015 --to-year 2025
```

Cada búsqueda crea `searches/AAAA-MM-DD_HHMM_<tabla>/` con `results.csv`, `results.bib` (para Zotero), `report.md` (consultas exactas, recuentos tipo PRISMA y avisos) y `raw/` (respuestas originales).

- **Scopus:** necesita `SCOPUS_API_KEY` en el `.env` de biblio-search y **la VPN de la universidad**; sin ella, Scopus devuelve la vista `STANDARD`, **sin abstracts**, y `classify` marcará esos artículos como `SKIPPED`. El `report.md` lo avisa.
- **PubMed:** `NCBI_API_KEY` opcional (más rápido). **Crossref y arXiv:** sin clave; arXiv es lento (1 petición cada 3 s).

**3. Unir varias búsquedas** (si has hecho más de una consulta) en un único corpus sin duplicados:

```bash
uv run biblio-search merge searches/2026-11-21_* --out merged/final
```

Produce `merged/final/merged.csv`, `merged.bib` y `merge_report.md` (cuántos artículos aporta cada búsqueda y cuántos duplicados se quitaron). Dos registros son el mismo artículo si comparten DOI o título normalizado y año.

**4. Comprobar y pasar el corpus a biblio-llm.** Antes de clasificar, mira cuántos artículos no tienen abstract (`classify` no puede evaluarlos):

```bash
python3 -c "import csv; r=list(csv.DictReader(open('merged/final/merged.csv', encoding='utf-8-sig'))); print(len(r), 'artículos,', sum(not x['abstract'].strip() for x in r), 'sin abstract')"
cp merged/final/merged.csv ~/ruta/a/biblio_llm/plantillas/papers.csv
```

Copiarlo como `papers.csv` es opcional: `classify` también acepta la ruta de `merged.csv` (o de un `results.csv`) directamente. Las columnas `title`, `abstract`, `year` y `doi` se reconocen solas.

## Cribado YES/NO (`classify`)

Pregunta al modelo, para cada artículo y cada línea de `clasificador.txt`, si el abstract responde YES o NO.

**`clasificador.txt`**: una pregunta por línea, en inglés (el modelo responde de forma más estable). Las líneas vacías y las que empiezan por `#` se ignoran. Por defecto se busca en el directorio desde el que ejecutas el comando; con `--preguntas` indicas otra ruta.

```text
# Preguntas del Módulo 1: personnel scheduling con metaheurísticas
Does the paper use a metaheuristic algorithm?
Is the paper about nurse or staff scheduling?
```

**Entrada:**
- **Excel** del curso (`articulos.xlsx`).
- **CSV** de PubMed, Scopus o biblio-search. El separador (`,` `;` o tabulador) y la codificación (UTF-8 o Windows-1252) se detectan solos. Si el CSV está mal formado, el error dice en qué línea y por qué.

**Salida:** `runs/<fecha>_clasificacion-<archivo>/`

```
articulos_clasificado_abstract.xlsx   todas las columnas de entrada + una por pregunta
articulos_clasificado_abstract.csv    la misma tabla en CSV (UTF-8, se abre bien en Excel y Numbers)
clasificador.txt                      copia de las preguntas usadas
prompt.txt                            mensajes enviados al modelo
meta.json                             sha256 de la entrada, modelo + digest, opciones, recuento
```

**Formato de las celdas** (`--formato`):

| `curso` (por defecto) | `detallado` |
|---|---|
| Una columna por pregunta: `YES – uses a genetic algorithm`, `NO – …`, `Error: …`, `SKIPPED – abstract vacío` | Dos columnas por pregunta: `YES`/`NO` y `<pregunta> (motivo)` |

El formato `curso` es el que espera el Módulo 5: se filtra con "empieza por YES".

**Robustez:**
- La respuesta está forzada a `YES` o `NO`; si Ollama falla o responde otra cosa, se reintenta una vez y, si vuelve a fallar, la celda queda como `Error: …`.
- Un abstract vacío no se envía al modelo: queda como `SKIPPED`.
- Con `Ctrl+C` se guardan los artículos ya clasificados.
- `--no-think` es mucho más rápido y suficiente para preguntas YES/NO.

## Extracción, temas y vacíos (`extract`)

Implementa la Guía Operativa (plantillas 4.1–4.5) y la Guía Práctica (pasos 1–7) del Módulo 4:

| Paso | Qué hace | Quién lo hace |
|---|---|---|
| 1. Entradas | `paper_id` (P01, P02…), `title`, `year` y `source` de cada artículo | código, desde el archivo: no se pueden inventar |
| 2. Fichas | `problem`, `contribution`, `method`, `data_setup`, `results`, `limitations`, `keywords`; lo que no está en el abstract queda `not_specified` | modelo (plantilla 4.1, JSON Schema) |
| — Verificación | cada ficha contra su JSON Schema y con el verificador PASS/FAIL (4.3), que también recibe el abstract | código + modelo |
| 4. Normalización | variantes de una keyword (mayúsculas, guiones, plurales) se unifican en todas las fichas; las siglas no | código |
| 3. Tabla comparativa | `paper_id \| title \| problem \| method \| data_setup \| key_result \| limitations \| keywords` | código, desde las fichas |
| 5. Temas | 3–5 temas transversales con regla y evidencia `P01.method=…`, y familias de método | modelo (4.4) + comprobación con código |
| 6. Vacíos | 2–3 vacíos con tipo (coverage, method, evidence, generalization, consensus), evidencia y propuesta | modelo (4.5) + comprobación con código |
| 7. Matriz | tema × familia de método; cada celda lista los artículos | código |
| — Síntesis | 5–10 líneas que citan `paper_id` | modelo + comprobación con código |

**Comprobaciones con código** (FAIL si no se cumplen):
- cada `paper_id` citado en temas, métodos, vacíos y síntesis existe;
- cada evidencia tiene la forma `P01.campo=…`, con un campo real, de un artículo del tema;
- la tabla tiene exactamente las columnas fijas.

**Avisos** (no son FAIL): evidencia que no es copia literal de la ficha, artículos de un tema sin evidencia propia, artículos sin tema o sin familia de método.

Si los temas, los vacíos o la síntesis fallan, se reintenta una vez pasándole al modelo la lista de problemas. Los temas necesitan al menos 3 fichas; `--sin-grupos` deja solo fichas y tabla.

**Entrada:** las mismas que `classify`. Columnas que se reconocen si existen: año (`Year`, `Publication Year`, `Año`…), DOI y URL. Un DOI que no tiene forma de DOI (p. ej. un título desplazado en un export de PubMed) se deja vacío y se avisa en `verificacion.md`. `--si COLUMNA` (repetible) procesa solo las filas cuya columna empieza por YES: así se encadena con la salida de `classify`.

**Salida:** `runs/<fecha>_extraccion-<archivo>/`

```
inputs/P01.txt …         paper_id, title, year, doi/url y abstract
fichas/P01.json …        una ficha por artículo (ya normalizada)
normalizacion.md         keywords unificadas
tabla_comparativa.md     tabla con columnas fijas
tabla_comparativa.csv    la misma tabla en CSV (keywords separadas por "; ")
grupos.json              temas, familias de método y notas
matriz_cobertura.md      tema × método
vacios.json
sintesis.md              temas detectados + vacíos detectados + síntesis
verificacion.md          resultado de todas las comprobaciones
prompts/                 los prompts usados (ficha, verificador, temas, vacíos, síntesis)
meta.json                comando, sha256 de la entrada, modelo + digest, opciones
```

**Ejemplo de ficha:**

```json
{
  "paper_id": "P01",
  "title": "A matheuristic for customized multi-level multi-criteria university timetabling",
  "year": 2023,
  "source": {"doi": "10.1007/s10479-023-05325-2", "url": "https://doi.org/10.1007/s10479-023-05325-2"},
  "problem": "…",
  "contribution": "…",
  "method": "…",
  "data_setup": "not_specified",
  "results": "…",
  "limitations": "not_specified",
  "keywords": ["university timetabling", "matheuristic", "…"]
}
```

### Entrega del Módulo 4 (`--entrega`)

`--entrega M4_entrega_LuceroEric` copia, al terminar, lo que pide la Guía Práctica (§12) con sus nombres exactos:

```
M4_entrega_LuceroEric/
├── README.md              contexto, comando ejecutado, pasos y checklist comprobado
├── clasificador.txt       --clasificador, o el del run de classify si la entrada sale de uno
├── fichas/P01.json …
├── tabla_comparativa.md
├── tabla_comparativa.csv
├── matriz_cobertura.md
└── sintesis.md            temas derivados + vacíos
```

El checklist del README (§10 de la guía) se marca según las comprobaciones reales, y los avisos se listan debajo. Antes de entregar, revisa `sintesis.md` y completa la sección "Pensamiento crítico" del README. Si la carpeta ya existe y no está vacía, el comando se detiene antes de llamar al modelo. Comprimir el `.zip` queda en tus manos.

**Contexto del modelo:** los prompts de temas, vacíos y síntesis incluyen todas las fichas. Si no caben en `NUM_CTX`, Ollama recortaría el principio sin avisar; por eso esas llamadas amplían `num_ctx` automáticamente (en múltiplos de 4096) y lo registran en el log.

**Códigos de salida** (`classify`, `extract`, `analyze` y `sota`): `0` todo correcto · `1` algún `Error`, FAIL o interrupción · `2` entrada inválida u Ollama no disponible.

## Módulo 5: de las guías a los comandos

El Módulo 5 tiene dos fases (Guía Operativa §1.bis). Esta tabla dice qué paso de cada guía cubre cada comando y dónde queda el resultado:

| Guía | Paso | Cómo se hace aquí | Resultado |
|---|---|---|---|
| Práctica §1.bis / Operativa Fase A | Discriminador + preguntas abiertas sobre los PDFs (`resumir_articulos_ollama.py`) | `analyze` | `articulos_clasificacion_final.xlsx` |
| Práctica paso 0 / Operativa paso 0 | Tema, alcance y corpus (ideal 6–10 papers, 4–5 para empezar), IDs P01… | `sota --objetivo --alcance`; los IDs los pone `analyze` | aviso si el corpus se sale de 6–10 |
| Práctica paso 1 | Metadatos reales (no inventar) | Crossref por DOI, o `--metadata` revisado a mano | `corpus/metadata.csv` |
| Práctica paso 2 | Fichas (reutilizar las del M4) | `--fichas M4_entrega_…/fichas` + respuestas de `analyze` | `corpus/fichas_json/` |
| Práctica paso 3 / plantilla 7.1 | Outline comparativo, 3–6 secciones, 2–4 bullets | `sota` | `drafting/outline.md` |
| Práctica paso 4 / plantilla 7.2 | 8–15 claims con soporte o `UNSUPPORTED` | `sota` | `drafting/claims.json` |
| Práctica paso 5 / plantilla 7.3 | Intro 1–2 párrafos, secciones principales 3–6, síntesis 1–2; citas `[Pxx]` | `sota`, una llamada por sección | `drafting/secciones/`, `drafting/borrador_completo.md` |
| Práctica paso 6 / plantilla 7.4 | Verificador y corrección | `sota`: código + revisor LLM, nueva redacción y 2.ª ronda | `qa/issues.md` |
| Práctica paso 7 / plantilla 7.5 | Bibliografía APA desde metadatos | `sota`: la formatea el código | `refs/references_APA.txt` |
| Operativa §8 | Organización de archivos y decisiones de estilo | `sota` | `corpus/`, `drafting/`, `refs/`, `qa/decisiones_estilo.md` |
| Práctica §10 / Operativa §9 | Checklist final | marcada automáticamente en el README de la entrega | `README.md` |
| Práctica §12 | Entrega | `sota --entrega M5_entrega_ApellidoNombre` | carpeta lista para comprimir |

## Texto completo de los PDFs (`analyze`)

Fase A del Módulo 5 (equivale a `resumir_articulos_ollama.py`). Parte de `articulos_clasificado_abstract.xlsx` (salida de `classify`) y hace tres cosas:

1. **Filtra con `discriminador.txt`.** Una línea `Pregunta?=YES` por criterio; se aplican todos a la vez. La columna debe llamarse **exactamente** como la pregunta de tu `clasificador.txt` del Módulo 4 (si no, el error sugiere el nombre más parecido) y la celda debe **empezar** por el valor, así que `YES - genetic algorithm` cuenta como `YES`. Las líneas vacías y las que empiezan por `#` se ignoran. El resumen muestra cuántos artículos quedan tras cada criterio.

   ```text
   # discriminador.txt
   Does the paper use a metaheuristic algorithm?=YES
   Is the problem personnel scheduling or timetabling?=YES
   ```

2. **Busca el PDF de cada artículo filtrado** en `--pdfs` (y sus subcarpetas), con los nombres que tengan: primero por el **DOI** impreso en las dos primeras páginas, después por el **título** dentro del PDF y, por último, por el **nombre del archivo** (≥ 60 % de palabras del título). El resumen dice cómo se encontró cada uno, cuáles faltan y qué PDFs sobraron. **Solo necesitas los PDFs de los artículos que pasan el discriminador**: con la carpeta vacía, `analyze` no llama al modelo y te da la lista de los que faltan.
3. **Pregunta al texto completo** (primeras 10 páginas, máximo 15 000 caracteres, como en la guía; `--max-paginas` y `--max-caracteres` lo cambian) cada pregunta **abierta** de `clasificador_articulo.txt`, en inglés, una por línea. Si el texto no lo dice, la respuesta es `not_specified`. Si tu pregunta depende de resultados o discusión, que suelen estar más allá de la página 10, sube `--max-paginas` o revisa el PDF a mano.

```text
# clasificador_articulo.txt
What dataset or benchmark instances are used?
Which metaheuristic is proposed and how is it hybridised?
What are the main quantitative results compared with baselines?
What limitations do the authors acknowledge?
```

El run guarda `articulos_clasificacion_final.xlsx` (con `paper_id` P01, P02… y la columna `pdf`) y la misma tabla en `.csv`; el texto extraído de cada PDF en `textos/`; una copia del discriminador y de las preguntas; `prompt.txt`, y `meta.json` (comando, PDF y su `sha256` por artículo, cómo se encontró, recuentos). Sin PDF la celda dice `SKIPPED - sin PDF`; con un PDF escaneado sin texto, `SKIPPED - PDF sin texto (¿escaneado?)`. Con Ctrl+C se guarda lo ya analizado.

## Borrador del estado del arte (`sota`)

Fase B del Módulo 5. Recibe la carpeta del run de `analyze` y aplica las plantillas 7.1–7.5 de la Guía Operativa. Cada salida del modelo está forzada por un JSON Schema y se comprueba con código; si falla, se reintenta una vez con los problemas como feedback.

| Paso | Qué hace | Archivo del run |
|---|---|---|
| Metadatos | Autores, año, título, revista, volumen, número, páginas y DOI **reales**, de Crossref por DOI. Avisa si el título de Crossref no coincide con el tuyo (DOI equivocado) y de lo que falte. | `corpus/metadata.csv` |
| Fichas | Reutiliza las del Módulo 4 (`--fichas`) que coinciden por DOI o título; el resto se extraen del abstract. Se añaden las respuestas de `analyze` (`full_text_findings`). | `corpus/fichas_json/` |
| Outline (7.1) | Título, objetivo, alcance, principio de organización y 3–6 secciones con objetivo, 2–4 bullets y artículos: introducción, 1–2 secciones comparativas recomendadas, síntesis. | `drafting/outline.md` |
| Claims (7.2) | 8–15 afirmaciones `C01…` con soporte `[Pxx]`, `SUPPORTED` o `UNSUPPORTED` (con nota). | `drafting/claims.json` |
| Secciones (7.3) | Una llamada por sección, solo con sus fichas y claims. Introducción 1–2 párrafos, secciones principales 3–6, síntesis 1–2. Escribe por enfoques, con transición al empezar y mini-conclusión al terminar. Los claims `UNSUPPORTED` solo pueden aparecer como pregunta abierta. | `drafting/secciones/S1_….md` |
| Verificador (7.4) | Comprobaciones con código + revisor LLM, en formato *Issues / Suggested fixes*. Las secciones con problemas se redactan otra vez con esos problemas como feedback y se verifica de nuevo. | `qa/issues.md` |
| APA (7.5) | La bibliografía la **formatea el código** desde `metadata.csv`, en el orden de los IDs: el modelo no puede inventar autores, años ni DOIs. Lo que falta queda marcado `[MISSING: …]`. | `refs/references_APA.txt` |
| Estilo | Objetivo, alcance, estructura, tono, reglas de citas y terminología (keywords de las fichas). | `qa/decisiones_estilo.md` |

El borrador completo está en `drafting/borrador_completo.md`, con citas por ID (`[P01, P03]`) y la sección *References* (en la entrega se llama `borrador.md`). `drafting/borrador_citas_APA.md` es la misma versión con citas APA en el texto (`(Pérez et al., 2022)`).

**Comprobaciones con código** (además del revisor LLM, que busca contradicciones, términos inconsistentes, redundancias, saltos lógicos y secciones sin transición o mini-conclusión):

- todo `[Pxx]` citado existe y está en la bibliografía;
- cada párrafo de las secciones comparativas cita al menos un artículo;
- ningún claim `UNSUPPORTED` aparece afirmado con cita;
- número de párrafos por sección (1–2 / 3–6 / 1–2);
- texto tipo catálogo: una sección cuyos párrafos citan cada uno un solo artículo distinto;
- el borrador tiene 600–1200 palabras;
- el outline y los apartados del borrador coinciden.

**Opciones:**

- `--objetivo` (obligatorio): el tema del estado del arte en una frase.
- `--alcance`: qué entra y qué no (subtema, periodo, tipo de fuente). Va al outline, a la introducción y al README.
- `--estructura`: `hibrido` (por defecto), `tematico`, `metodologico` o `datos`. La guía desaconseja la cronológica.
- `--fichas CARPETA`: fichas del Módulo 4 para reutilizar.
- `--metadata metadata.csv`: usa un archivo revisado a mano en lugar de Crossref. Lo normal es copiar `corpus/metadata.csv`, completar lo que falte y volver a ejecutar. Acepta `,` o `;`.
- `--sin-crossref`: sin conexión; solo título, año y DOI del Excel.

Crossref no necesita clave. Si defines `BIBLIO_LLM_CONTACT_EMAIL` en tu `.env`, se envía en el `User-Agent` (lo que Crossref llama *polite pool*); si no, no se envía ningún correo.

Solo se genera APA (la guía permite APA o MLA). MLA necesita nombres completos de los autores y los metadatos guardan iniciales.

### Entrega del Módulo 5 (`--entrega`)

Copia lo que pide la Guía Práctica (§12) con sus nombres exactos:

```
M5_entrega_LuceroEric/
├── README.md                          contexto, comandos, pasos, checklist, rúbrica y decisiones
├── discriminador.txt                  filtros usados
├── clasificador_articulo.txt          preguntas abiertas
├── articulos_clasificacion_final.xlsx salida de analyze
├── metadata.csv                       autores/año/título/DOI reales
├── outline.md                         estructura del SOTA
├── claims.json                        8–15 afirmaciones con soporte por ID
├── borrador.md                        600–1200 palabras con citas [Pxx] + References
├── references_APA.txt
└── issues.md                          problemas del verificador + correcciones
```

El checklist del README (Práctica §10 y Operativa §9) se marca según las comprobaciones reales; la síntesis con patrones y vacíos queda para tu revisión. Si la carpeta ya existe y no está vacía, el comando se detiene antes de llamar al modelo.

## Módulo 5: ejemplo de ejecución

Caso: estado del arte sobre metaheurísticas para la planificación de turnos de personal, partiendo de la clasificación del Módulo 4. Todo se ejecuta desde la carpeta del repo.

**0. Comprobar el entorno**

```bash
uv run biblio-llm check            # Ollama y el modelo responden
uv run pytest -q                   # tests con Ollama simulado
```

**1. Preparar los dos archivos de entrada** (en la raíz del repo, o pasa su ruta con `--discriminador` y `--preguntas`):

```bash
cat > discriminador.txt <<'EOF'
Does the paper use a metaheuristic algorithm?=YES
Is the problem personnel scheduling or timetabling?=YES
EOF

cat > clasificador_articulo.txt <<'EOF'
What dataset or benchmark instances are used?
Which metaheuristic is proposed and how is it hybridised?
What are the main quantitative results compared with baselines?
What limitations do the authors acknowledge?
EOF
```

Las preguntas del discriminador se copian **tal cual** de `clasificador.txt` del Módulo 4 (son los nombres de columna del Excel).

**2. Saber qué PDFs hacen falta** (carpeta vacía: no hace preguntas al modelo):

```bash
mkdir -p ~/Papers/m5
uv run biblio-llm analyze runs/<fecha>_clasificacion-papers/articulos_clasificado_abstract.xlsx \
  --pdfs ~/Papers/m5
```

```text
Artículos en la entrada: 72
  Does the paper use a metaheuristic algorithm?=YES       → quedan 21
  Is the problem personnel scheduling or timetabling?=YES → quedan 7
Con PDF: 0/7
  ✗ P01 sin PDF: A hybrid genetic algorithm for nurse rostering …
  …
```

*(Salida orientativa.)* Si quedan menos de 6, revisa el criterio que más recorta antes de descargar nada. Esta ejecución deja una carpeta en `runs/` que puedes borrar.

**3. Descargar esos PDFs** en `~/Papers/m5` (con la VPN si hace falta). El nombre del archivo da igual.

**4. Fase A: preguntas sobre el texto completo** (primero 2 artículos de prueba):

```bash
uv run biblio-llm analyze runs/<fecha>_clasificacion-papers/articulos_clasificado_abstract.xlsx \
  --pdfs ~/Papers/m5 --limit 2
uv run biblio-llm analyze runs/<fecha>_clasificacion-papers/articulos_clasificado_abstract.xlsx \
  --pdfs ~/Papers/m5
```

Comprueba que dice `Con PDF: 7/7` y revisa las respuestas en `runs/<fecha>_analisis-articulos-clasificado-abstract/articulos_clasificacion_final.csv`.

**5. Fase B: borrador, verificación, bibliografía y entrega**

```bash
uv run biblio-llm sota runs/<fecha>_analisis-articulos-clasificado-abstract \
  --objetivo "Compare metaheuristic approaches to personnel scheduling and identify research gaps" \
  --alcance "Nurse and staff rostering in hospitals, 2015–2025, peer-reviewed journal and conference papers" \
  --estructura hibrido \
  --fichas M4_entrega_LuceroEric/fichas \
  --entrega M5_entrega_LuceroEric
```

```text
Artículos: 7 (fichas reutilizadas del M4: 3)
Outline: PASS
Claims: PASS
Borrador: 912 palabras en 4 secciones
Verificación: ronda 1 3 problemas · correcciones 2 · quedan 0
```

*(Salida orientativa.)* Con menos de 6 artículos aparece además un aviso `⚠`, que también queda en el README de la entrega.

**6. Revisar y completar a mano**

1. Lee `M5_entrega_LuceroEric/borrador.md`: que cada `[Pxx]` diga lo que dice ese artículo y que la síntesis tenga patrones y 1–2 vacíos.
2. Mira la "Ronda 2" de `issues.md` y anota en "Revisión manual" lo que corrijas.
3. Si `references_APA.txt` tiene `[MISSING: …]`: copia `runs/<fecha>_sota-…/corpus/metadata.csv`, complétalo y repite el paso 5 con `--metadata metadata.csv` y otra carpeta de `--entrega` (una entrega existente no se sobrescribe).
4. En el `README.md` de la entrega, completa "Decisiones" (por qué esa estructura).

**7. Empaquetar**

```bash
zip -r M5_entrega_LuceroEric.zip M5_entrega_LuceroEric
```

## Reproducibilidad

- **`meta.json` guarda el `digest` del modelo.** Si actualizas `deepseek-r1:14b`, el nombre sigue igual pero el modelo cambia; el digest lo deja registrado.
- **`meta.json` guarda el `sha256` del archivo de entrada** (`classify`, `extract`, `analyze` y `sota`): identifica exactamente qué datos se procesaron.
- **Con `TEMPERATURE=0` y `SEED` fijos**, repetir la consulta con el mismo modelo debería dar la misma respuesta.
- **Los prompts exactos** se guardan en cada run.

## Idioma

En `run`, el idioma se pide tres veces: en el mensaje de sistema, en la plantilla (`IDIOMA DE RESPUESTA`) y en las instrucciones. Las **claves** del JSON y las **cabeceras** de las tablas no se traducen nunca, para que la validación funcione en cualquier idioma.

En `classify`, las preguntas van en inglés. En `extract`, las fichas se escriben en inglés por defecto (`--idioma` lo cambia); como los abstracts suelen estar en inglés, así se evita que el modelo traduzca y pierda precisión.

`deepseek-r1` razona en inglés aunque responda en español. Es normal que `razonamiento.txt` esté en inglés.

## Ajustes (`.env`)

Todas las variables llevan el prefijo `BIBLIO_LLM_`, para que variables genéricas de otros proyectos (`MODEL`, `TEMPLATES_DIR`…) no se cuelen en esta configuración.

| Variable | Por defecto | Notas |
|---|---|---|
| `BIBLIO_LLM_MODEL` | `deepseek-r1:14b` | Cualquier modelo instalado en Ollama |
| `BIBLIO_LLM_THINK` | `true` | Razonamiento del modelo; más lento, a menudo mejor resultado. `--think`/`--no-think` lo cambian en cada comando |
| `BIBLIO_LLM_NUM_PREDICT` | `8192` | Máximo de tokens **incluido el razonamiento**. Si `meta.json` dice `"truncated": true`, súbelo |
| `BIBLIO_LLM_NUM_CTX` | `8192` | Ventana de contexto (en `extract` se amplía sola para temas, vacíos y síntesis) |
| `BIBLIO_LLM_REQUEST_TIMEOUT` | `900` | Segundos por respuesta |
| `BIBLIO_LLM_TEMPERATURE`, `BIBLIO_LLM_SEED` | `0`, `42` | Reproducibilidad |
| `BIBLIO_LLM_TEMPLATES_DIR`, `BIBLIO_LLM_RUNS_DIR` | `plantillas`, `runs` | Carpetas de plantillas y de resultados |
| `BIBLIO_LLM_DEFAULT_IDIOMA`, `BIBLIO_LLM_DEFAULT_AUDIENCIA` | | Valores por defecto de `run --idioma` y `--audiencia` |
| `BIBLIO_LLM_CONTACT_EMAIL` | | Opcional: correo para identificar las consultas a Crossref en `sota` |

Si un modelo no respeta bien el esquema mientras razona, prueba con `--no-think`.

## Tiempo orientativo

Con `deepseek-r1:14b` en un Mac con Apple Silicon, cada llamada tarda de unos segundos (`--no-think`) a más de un minuto (con razonamiento).

- `classify`: artículos × preguntas llamadas. 10 artículos × 4 preguntas = 40.
- `extract`: 2 llamadas por artículo (ficha + verificador) + 3 (temas, vacíos, síntesis). 12 artículos ≈ 27.
- `analyze`: artículos con PDF × preguntas. 10 artículos × 4 preguntas = 40 (prompts largos: cada una tarda más que en `classify`).
- `sota`: fichas nuevas + outline + claims + una por sección + 1–2 verificaciones + las secciones corregidas. Con 4 secciones ≈ 10–15.

Prueba siempre primero con `--limit 3`.

## Estructura

```
plantillas/                  editables: se rellenan {TEMA}, {IDIOMA} y {AUDIENCIA}
src/biblio_llm/
├── __main__.py              CLI
├── config.py                ajustes del .env (prefijo BIBLIO_LLM_)
├── ollama_client.py         llamadas a /api/chat, errores claros, separación del razonamiento
├── prompts.py               carga y relleno de plantillas (falla si queda un {MARCADOR})
├── schemas.py               JSON Schema de cada salida de `run`
├── tasks.py                 las tres tareas y el paso de JSON a tabla Markdown
├── runner.py                carpeta del run, ejecución y meta.json
├── validation.py            validación (equivale a validate_outputs.py del curso)
├── classify.py              cribado YES/NO de abstracts; lectura de .xlsx y .csv
├── extract.py               fichas, tabla, temas, vacíos, matriz, síntesis y entrega
├── analyze.py               discriminador, PDFs y preguntas abiertas (M5, fase A)
└── sota.py                  metadatos, outline, claims, borrador, verificador, APA (M5, fase B)
```

## Desarrollo

```bash
make test     # tests con Ollama simulado: no requiere GPU ni modelo
make check    # lint + tests
```
