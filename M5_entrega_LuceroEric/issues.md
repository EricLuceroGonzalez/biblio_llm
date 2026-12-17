# Issues: verificación y correcciones

Verificador = plantilla 7.4 de la Guía Operativa (LLM, no reescribe) + comprobaciones con código: citas a IDs que no existen, párrafos sin cita, claims UNSUPPORTED afirmados como hechos, párrafos por sección (guía: 1–2 / 3–6 / 1–2), texto tipo catálogo y número de palabras (600–1200).

## Ronda 1: problemas detectados

### Issues

- **Multi-objective Optimization in Personnel Scheduling** · `uncited_claim` (código): párrafo 5: no tiene ninguna cita [Pxx]
- **global** · `other` (código): el borrador tiene 1298 palabras (se piden 600–1200)
- **Introduction** · `inconsistent_term` (verificador LLM): Claim about advancements in metaheuristic algorithms and AI techniques over the past five years without citation.
- **Introduction** · `inconsistent_term` (verificador LLM): Claim about the review focusing on the period from 2022 to 2027 without citation.
- **Synthesis and Research Gaps** · `redundancy` (verificador LLM): Redundancy in the Synthesis and Research Gaps section, where similar points are repeated multiple times.
- **Synthesis and Research Gaps** · `catalog` (verificador LLM): Catalogue style in the Synthesis and Research Gaps section, where each sentence starts with a similar structure without comparing approaches or providing a deeper analysis.
- **Multi-objective Optimization in Personnel Scheduling** · `missing_transition` (verificador LLM): Comparative sections without a transition or a closing mini-conclusion in the Multi-objective Optimization in Personnel Scheduling section.
- **Dynamic and Real-Time Adjustments** · `missing_transition` (verificador LLM): Comparative sections without a transition or a closing mini-conclusion in the Dynamic and Real-Time Adjustments section.
- **Hybrid Metaheuristics** · `missing_transition` (verificador LLM): Comparative sections without a transition or a closing mini-conclusion in the Hybrid Metaheuristics section.
- **Dynamic and Real-Time Adjustments** · `missing_reference` (verificador LLM): Invalid citations in the Dynamic and Real-Time Adjustments section ([P02], [P07], [P11]) that are not in the list of available IDs.
- **Synthesis and Research Gaps** · `missing_reference` (verificador LLM): Invalid citations in the Synthesis and Research Gaps section ([C01] to [C14]) that are not in the list of available IDs.

### Suggested fixes (sin reescritura completa)

- **global**: acorta o amplía las secciones centrales
- **Introduction**: Add a citation for this claim, e.g., [P01].
- **Introduction**: Add a citation for this claim, e.g., [P71].
- **Synthesis and Research Gaps**: Remove redundant sentences and streamline the content.
- **Synthesis and Research Gaps**: Reorganize the content to compare approaches and provide a deeper analysis.
- **Multi-objective Optimization in Personnel Scheduling**: Add a transition and a closing mini-conclusion to this section.
- **Dynamic and Real-Time Adjustments**: Add a transition and a closing mini-conclusion to this section.
- **Hybrid Metaheuristics**: Add a transition and a closing mini-conclusion to this section.
- **Dynamic and Real-Time Adjustments**: Remove invalid citations or replace them with valid ones from the available IDs.
- **Synthesis and Research Gaps**: Remove invalid citations or replace them with valid ones from the available IDs.

## Correcciones aplicadas

- «Introduction»: redactada de nuevo para corregir 2 problema(s) (178 → 128 palabras).
- «Multi-objective Optimization in Personnel Scheduling»: redactada de nuevo para corregir 2 problema(s) (321 → 326 palabras).
- «Dynamic and Real-Time Adjustments»: redactada de nuevo para corregir 2 problema(s) (259 → 265 palabras).
- «Hybrid Metaheuristics»: redactada de nuevo para corregir 1 problema(s) (274 → 327 palabras).
- «Synthesis and Research Gaps»: redactada de nuevo para corregir 3 problema(s) (266 → 209 palabras).

## Ronda 2: problemas que quedan

### Issues

- **global** · `other` (código): el borrador tiene 1255 palabras (se piden 600–1200)
- **Introduction** · `inconsistent_term` (verificador LLM): Claim about the scope being defined by papers published between 2022 and 2027 is made without citation.
- **Multi-objective Optimization in Personnel Scheduling** · `inconsistent_term` (verificador LLM): Claim about the versatility of NSGA-II across diverse scheduling contexts is made without specific citations beyond P01 and P22.
- **Dynamic and Real-Time Adjustments** · `catalog` (verificador LLM): Comparison between [P02] and [P07] is made without sufficient context or transition.
- **Hybrid Metaheuristics** · `inconsistent_term` (verificador LLM): Claim about the integration of GAs with GNNs is made without sufficient explanation of how they complement each other.
- **Synthesis and Research Gaps** · `catalog` (verificador LLM): Transition between discussing hybrid metaheuristics and their scalability is abrupt.

### Suggested fixes (sin reescritura completa)

- **global**: acorta o amplía las secciones centrales
- **Introduction**: Remove the claim or provide a citation for the timeframe of the review scope [P71].
- **Multi-objective Optimization in Personnel Scheduling**: Limit the claim to the specific applications cited (P01 and P22) or add additional citations.
- **Dynamic and Real-Time Adjustments**: Add a brief transition or context before comparing the approaches.
- **Hybrid Metaheuristics**: Clarify the relationship between GAs and GNNs in the hybrid approach.
- **Synthesis and Research Gaps**: Add a closing mini-conclusion to synthesize the findings and research gaps.

## Metadatos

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

## Revisión manual

- [ ] He leído el borrador completo y las citas corresponden a lo que dice cada artículo.
- [ ] *(añade aquí tus correcciones a mano, si las hiciste)*
