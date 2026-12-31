"""Nettoie le registre Enedis 2025 des installations de production et de stockage.

Entrée : data/raw/installations_2025.csv (Open Data Enedis, Licence Ouverte 2.0)
Sorties (data/clean/) :
  installations.csv          une ligne par installation >= 36 kW raccordée au réseau Enedis
  petites_installations.csv  installations < 36 kW agrégées par commune et filière (France métropolitaine)
  departements.csv           table de dimension commune aux deux tables
  indicateurs.json           chiffres clés, pour vérifier le tableau de bord Power BI
Usage : uv run python scripts/clean.py data/raw/installations_2025.csv data/clean
"""
import json
import sys

import pandas as pd

src, out = sys.argv[1], sys.argv[2]
df = pd.read_csv(src, sep=';', encoding='utf-8-sig', low_memory=False,
                 dtype={'codeRegion': str, 'codeDepartement': str, 'codeINSEECommune': str})
METRO = {'11', '24', '27', '28', '32', '44', '52', '53', '75', '76', '84', '93'}  # régions desservies par Enedis

# ---- installations individuelles (>= 36 kW), toutes gérées par Enedis ----
ind = df[df.nbInstallations == 1].copy()
ind['date'] = pd.to_datetime(ind.dateRaccordement, format='%d/%m/%Y', errors='coerce')
n0 = len(ind)
ind = ind[ind.date.dt.year >= 1950]  # 7 dates fictives (01/01/1900) = date inconnue
dropped = n0 - len(ind)
mode = ind.modeRaccordement.str.strip().str.capitalize().fillna('Non renseigné')
inst = pd.DataFrame({
    'Nom': ind.nomInstallation.str.strip(),
    'Commune': ind.commune,
    'Code INSEE': ind.codeINSEECommune,
    'Code département': ind.codeDepartement.str.zfill(2),
    'Poste source': ind.posteSource.fillna('Non renseigné'),
    'Tension': ind.tensionRaccordement,
    'Mode de raccordement': mode,
    'Filière': ind.filiere,
    'Technologie': ind.technologie.fillna('Non renseigné'),
    'Puissance (kW)': ind.puisMaxInstallee.round(2),
    'Date de raccordement': ind.date.dt.strftime('%Y-%m-%d'),
})
inst = inst[inst['Puissance (kW)'].notna()]

# ---- petites installations (< 36 kW), agrégées par commune ; hors Corse et outre-mer ----
agg = df[(df.nbInstallations > 1) & df.codeRegion.isin(METRO)]
no_dep = int(agg.codeDepartement.isna().sum())
agg = agg[agg.codeDepartement.notna()]  # quelques lignes sans département
petites = pd.DataFrame({
    'Commune': agg.commune,
    'Code INSEE': agg.codeINSEECommune,
    'Code département': agg.codeDepartement.str.zfill(2),
    'Filière': agg.filiere,
    'Nombre': agg.nbInstallations.astype(int),
    'Puissance (kW)': agg.puisMaxInstallee.round(2),
})
petites = petites[petites['Puissance (kW)'].notna()]

# ---- dimension départements ----
both = pd.concat([ind[['codeDepartement', 'departement', 'codeRegion', 'region']],
                  agg[['codeDepartement', 'departement', 'codeRegion', 'region']]])
dep = (both.dropna().assign(codeDepartement=lambda d: d.codeDepartement.str.zfill(2))
       .drop_duplicates('codeDepartement').sort_values('codeDepartement'))
dep = dep.rename(columns={'codeDepartement': 'Code département', 'departement': 'Département',
                          'codeRegion': 'Code région', 'region': 'Région'})
missing = set(inst['Code département']) | set(petites['Code département'])
assert missing <= set(dep['Code département']), missing - set(dep['Code département'])

for name, t in [('installations', inst), ('petites_installations', petites), ('departements', dep)]:
    t.to_csv(f'{out}/{name}.csv', index=False, encoding='utf-8')

# ---- chiffres clés (pour contrôler Power BI) ----
year = pd.to_datetime(inst['Date de raccordement']).dt.year
k = {
    'installations_36kW_et_plus': int(len(inst)),
    'lignes_ecartees_date_fictive': int(dropped),
    'lignes_agregees_sans_departement': no_dep,
    'puissance_totale_MW': round(inst['Puissance (kW)'].sum() / 1000, 1),
    'part_HTA_pct': round(100 * (inst.Tension == 'HTA').mean(), 1),
    'raccordements_2024': int((year == 2024).sum()),
    'raccordements_2025': int((year == 2025).sum()),
    'evolution_2025_vs_2024_pct': round(100 * ((year == 2025).sum() / (year == 2024).sum() - 1), 1),
    'MW_raccordes_2025': round(inst.loc[year == 2025, 'Puissance (kW)'].sum() / 1000, 1),
    'postes_source': int(inst.loc[inst['Poste source'] != 'Non renseigné', 'Poste source'].nunique()),
    'petites_installations_metropole': int(petites['Nombre'].sum()),
    'petites_installations_MW': round(petites['Puissance (kW)'].sum() / 1000, 1),
    'raccordements_par_annee': {int(y): int(n) for y, n in year.value_counts().sort_index().items() if y >= 2012},
}
json.dump(k, open(f'{out}/indicateurs.json', 'w'), ensure_ascii=False, indent=1)
print(json.dumps({x: v for x, v in k.items() if x != 'raccordements_par_annee'}, ensure_ascii=False, indent=1))
