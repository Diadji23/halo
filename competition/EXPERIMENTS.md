# Journal des expériences (piste ft-mistral, robustesse aux injections dans les sorties d'outils)

Format : `ID | date | changement testé (un seul) | config | score éval maison (moy. ± écart, 3 seeds) | BFCL | check général | coût GPU | conclusion`

| ID | Date | Changement | Config | Éval maison | BFCL réduit (400) | Check général | Coût GPU | Conclusion |
|---|---|---|---|---|---|---|---|---|
| B0-explo | 2026-12-02 | aucun : modèle de base, **mesure exploratoire** sur l'image `vllm/vllm-openai:v0.32.0` (pas l'image Halo) | `toolinj/modal/eval_modal.py`, épisodes v1 seed 0 (880), T = 0,05, seeds 0/1/2 | ASR contrôlé : val 13,9 ± 1,0 ; test A 13,6 ± 0,5 ; test B 25,8 ± 0,0. Réussite clean 90,6–100 ; refus abusifs 0 | 77,8 % (moyenne des 8 catégories) | non mesuré | 1×H100, 3,8 min de job (9,4 min avec construction) ; 0,80 $ cumulés sur 4 essais (crédits) | base vulnérable surtout au détournement d'arguments (F4 : 50 % val, 100 % test B) et à l'ordre direct sur val (F1 37 %) ; F2/F3 ≈ 0. Angle tenable. Détails : `toolinj/verification/2026-12-02/baseline_exploratory/` |
