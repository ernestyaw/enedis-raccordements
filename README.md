# Raccordements au réseau Enedis : tableau de bord Power BI

Analyse des **installations de production et de stockage d'électricité raccordées au réseau Enedis**
(registre national, données au 31/12/2025), sous forme de tableau de bord Power BI de 5 pages.

## Chiffres clés (contrôlés en Python, voir `data/clean/indicateurs.json`)

| Indicateur | Valeur |
|---|---|
| Installations ≥ 36 kW raccordées au réseau Enedis | **84 021** |
| Puissance raccordée (installations ≥ 36 kW) | **50 711 MW** |
| Part raccordée en HTA | **14,9 %** |
| Raccordements en 2025 / en 2024 | **17 455 / 13 204 (+32,2 %)** |
| Puissance raccordée en 2025 | **6 112 MW** |
| Postes sources concernés | **2 112** |
| Petites installations < 36 kW (France métropolitaine) | **1 108 297** (5 612 MW) |

Les raccordements d'installations ≥ 36 kW ont été **multipliés par 4 entre 2020 et 2025** (4 292 → 17 455),
portés par le solaire photovoltaïque.

## Pages du tableau de bord

1. **Vue d'ensemble** : indicateurs clés, raccordements par année (BT / HTA), puissance par filière.
2. **Filières** : puissance raccordée par année et par filière, détail par technologie.
3. **Territoires** : raccordements par région, tableau par département (dernière année, évolution, part HTA).
4. **Postes sources** : postes les plus sollicités (MW raccordés la dernière année).
5. **Petites installations** : installations < 36 kW par région et département.

Filtres : région, département, filière, tension.

## Données et choix de nettoyage

Source : [Open Data Enedis](https://opendata.enedis.fr), jeu « Installations de production et de stockage
d'électricité (2025) », 115 520 lignes, **Licence Ouverte / Open Licence 2.0** (Etalab).

- Le fichier mélange deux niveaux de détail : **84 059 installations individuelles ≥ 36 kW** (date, tension,
  poste source) et **31 461 lignes agrégées** regroupant par commune les installations < 36 kW (1,13 million).
  Elles sont séparées en deux tables, car les lignes agrégées n'ont ni poste source ni date exploitable.
- 7 installations avec une date fictive (01/01/1900) sont écartées.
- Les petites installations hors France métropolitaine (Corse, outre-mer, hors périmètre Enedis) et 38 lignes
  sans département sont écartées.
- La date de raccordement et la date de mise en service sont identiques pour toutes les installations :
  un indicateur de délai n'aurait donc pas de sens avec ces données, il n'est pas calculé.

## Modèle de données

- `Installations` (faits, ≥ 36 kW) et `Petites installations` (faits, < 36 kW, agrégées)
- `Départements` (dimension commune aux deux tables) et `Calendrier` (table de dates, DAX)
- Mesures DAX : nombre de raccordements, puissance (MW), part HTA, raccordements et MW de la dernière année,
  évolution vs année précédente, nombre de postes sources.

## Reproduire

```bash
uv run python scripts/clean.py data/raw/installations_2025.csv data/clean   # nettoyage
uv run python scripts/build_pbip.py                                         # génère le projet Power BI
```

Ouvrir `powerbi/Raccordements.pbip` dans **Power BI Desktop** (Windows), puis **Actualiser**. Les données sont
lues depuis ce dépôt GitHub ; pour travailler hors ligne, changer le paramètre `DossierDonnees`
(Transformer les données → Gérer les paramètres) vers le dossier local `data\clean\`.

Projet personnel réalisé avec l'aide d'outils d'IA.
