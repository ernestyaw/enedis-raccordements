"""Génère le projet Power BI (format PBIP : modèle TMDL + rapport PBIR) à partir de zéro.

Usage : uv run python scripts/build_pbip.py [URL ou dossier des CSV nettoyés]
Ouvrir ensuite powerbi/Raccordements.pbip dans Power BI Desktop (Windows) puis « Actualiser ».
"""
import json
import re
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / 'powerbi'
NAME = 'Raccordements'
DATA = sys.argv[1] if len(sys.argv) > 1 else \
    'https://raw.githubusercontent.com/ernestyaw/enedis-raccordements/main/data/clean/'
NS = uuid.UUID('6f1c2a9e-5b3d-4e8a-9c71-2d4b8e0f1a37')
SCHEMA = 'https://developer.microsoft.com/json-schemas/fabric'
COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']


def tag(*parts):  # stable lineage tags, so regenerating doesn't look like a new model
    return str(uuid.uuid5(NS, '/'.join(parts)))


def q(name):  # TMDL / DAX quoting for names with spaces, accents or symbols
    return name if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) else "'" + name.replace("'", "''") + "'"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def wjson(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2) + '\n')


# ------------------------------------------------------------------ semantic model (TMDL)
T = 'Installations'
P = 'Petites installations'
D = 'Départements'
C = 'Calendrier'

TABLES = {
    T: ('installations.csv', [
        ('Nom', 'string', 'text'), ('Commune', 'string', 'text'), ('Code INSEE', 'string', 'text'),
        ('Code département', 'string', 'text'), ('Poste source', 'string', 'text'), ('Tension', 'string', 'text'),
        ('Mode de raccordement', 'string', 'text'), ('Filière', 'string', 'text'), ('Technologie', 'string', 'text'),
        ('Puissance (kW)', 'double', 'number'), ('Date de raccordement', 'dateTime', 'date')]),
    P: ('petites_installations.csv', [
        ('Commune', 'string', 'text'), ('Code INSEE', 'string', 'text'), ('Code département', 'string', 'text'),
        ('Filière', 'string', 'text'), ('Nombre', 'int64', 'Int64.Type'), ('Puissance (kW)', 'double', 'number')]),
    D: ('departements.csv', [
        ('Code département', 'string', 'text'), ('Département', 'string', 'text'),
        ('Code région', 'string', 'text'), ('Région', 'string', 'text')]),
}

MEASURES = {
    T: [
        ('Nb raccordements', f'COUNTROWS({T})', '#,0'),
        ('Puissance raccordée (MW)', f"DIVIDE(SUM({T}[Puissance (kW)]), 1000)", '#,0.0'),
        ('Puissance moyenne (kW)', f"AVERAGE({T}[Puissance (kW)])", '#,0'),
        ('Part HTA', f'DIVIDE(CALCULATE([Nb raccordements], {T}[Tension] = "HTA"), [Nb raccordements])', '0.0%'),
        ('Nb postes source',
         f'CALCULATE(DISTINCTCOUNT({T}[Poste source]), {T}[Poste source] <> "Non renseigné")', '#,0'),
        ('Raccordements dernière année',
         f'VAR AnneeMax = MAX({C}[Année])\nRETURN CALCULATE([Nb raccordements], {C}[Année] = AnneeMax)', '#,0'),
        ('MW raccordés dernière année',
         f'VAR AnneeMax = MAX({C}[Année])\nRETURN CALCULATE([Puissance raccordée (MW)], {C}[Année] = AnneeMax)',
         '#,0.0'),
        ('Évolution vs année précédente',
         f'VAR AnneeMax = MAX({C}[Année])\n'
         f'VAR N = CALCULATE([Nb raccordements], {C}[Année] = AnneeMax)\n'
         f'VAR N1 = CALCULATE([Nb raccordements], {C}[Année] = AnneeMax - 1)\n'
         'RETURN DIVIDE(N - N1, N1)', '+0.0%;-0.0%;0.0%'),
    ],
    P: [
        ('Nb petites installations', f"SUM({q(P)}[Nombre])", '#,0'),
        ('Puissance petites installations (MW)', f"DIVIDE(SUM({q(P)}[Puissance (kW)]), 1000)", '#,0.0'),
        ('Puissance moyenne petites (kW)',
         f"DIVIDE(SUM({q(P)}[Puissance (kW)]), [Nb petites installations])", '#,0.0'),
    ],
}


def measure_tmdl(table, name, expr, fmt):
    lines = expr.split('\n')
    if len(lines) == 1:
        head = f'\tmeasure {q(name)} = {expr}\n'
    else:
        head = f'\tmeasure {q(name)} =\n' + ''.join(f'\t\t\t{l}\n' for l in lines)
    return head + f'\t\tformatString: {fmt}\n\t\tlineageTag: {tag(table, "m", name)}\n\n'


def table_tmdl(table, csv, cols):
    s = f'table {q(table)}\n\tlineageTag: {tag(table)}\n\n'
    for m in MEASURES.get(table, []):
        s += measure_tmdl(table, *m)
    for name, dtype, _ in cols:
        s += f'\tcolumn {q(name)}\n\t\tdataType: {dtype}\n'
        if dtype == 'double':
            s += '\t\tformatString: #,0.0\n'
        elif dtype == 'int64':
            s += '\t\tformatString: #,0\n'
        elif dtype == 'dateTime':
            s += '\t\tformatString: dd/mm/yyyy\n'
        s += (f'\t\tlineageTag: {tag(table, "c", name)}\n'
              f'\t\tsummarizeBy: {"sum" if dtype in ("double", "int64") else "none"}\n'
              f'\t\tsourceColumn: {name}\n\n')
    nums = [n for n, d, _ in cols if d != 'string']
    types = ', '.join(f'{{"{n}", {("type " + m) if m in ("text", "number", "date") else m}}}' for n, _, m in cols)
    m = [
        'let',
        f'    Fichier = DossierDonnees & "{csv}",',
        '    Contenu = if Text.StartsWith(DossierDonnees, "http") then Web.Contents(Fichier) else File.Contents(Fichier),',
        '    Source = Csv.Document(Contenu, [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        '    Entetes = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),',
        (f'    Vides = Table.ReplaceValue(Entetes, "", null, Replacer.ReplaceValue, {{{", ".join(chr(34) + n + chr(34) for n in nums)}}}),'
         if nums else '    Vides = Entetes,'),
        f'    Types = Table.TransformColumnTypes(Vides, {{{types}}}, "en-US")',
        'in',
        '    Types',
    ]
    s += f'\tpartition {q(table)} = m\n\t\tmode: import\n\t\tsource =\n' + ''.join(f'\t\t\t\t{l}\n' for l in m)
    return s + '\n'


def calendar_tmdl():
    return (f'table {C}\n\tdataCategory: Time\n\tlineageTag: {tag(C)}\n\n'
            f'\tcolumn Date\n\t\tdataType: dateTime\n\t\tisKey\n\t\tformatString: dd/mm/yyyy\n'
            f'\t\tlineageTag: {tag(C, "c", "Date")}\n\t\tsummarizeBy: none\n\t\tisNameInferred\n'
            '\t\tsourceColumn: [Date]\n\n'
            f'\tcolumn Année\n\t\tdataType: int64\n\t\tformatString: 0\n'
            f'\t\tlineageTag: {tag(C, "c", "Année")}\n\t\tsummarizeBy: none\n\t\tisNameInferred\n'
            '\t\tsourceColumn: [Année]\n\n'
            f'\tcolumn Mois\n\t\tdataType: int64\n\t\tformatString: 0\n'
            f'\t\tlineageTag: {tag(C, "c", "Mois")}\n\t\tsummarizeBy: none\n\t\tisNameInferred\n'
            '\t\tsourceColumn: [Mois]\n\n'
            f'\tpartition {C} = calculated\n\t\tmode: import\n'
            '\t\tsource = ADDCOLUMNS(CALENDAR(DATE(1950, 1, 1), DATE(2025, 12, 31)), "Année", YEAR([Date]), '
            '"Mois", MONTH([Date]))\n\n')


def build_model(sm):
    d = sm / 'definition'
    wjson(sm / 'definition.pbism', {'$schema': f'{SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json',
                                    'version': '4.0', 'settings': {}})
    write(d / 'database.tmdl', 'database\n\tcompatibilityLevel: 1600\n\n')
    write(d / 'model.tmdl', 'model Model\n\tculture: fr-FR\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n'
                            '\tsourceQueryCulture: fr-FR\n\tdataAccessOptions\n\t\tlegacyRedirects\n'
                            '\t\treturnErrorValuesAsNull\n\n')
    write(d / 'expressions.tmdl',
          f'expression DossierDonnees = "{DATA}" meta [IsParameterQuery = true, Type = "Text", '
          f'IsParameterQueryRequired = true]\n\tlineageTag: {tag("param")}\n\n'
          '\tannotation PBI_ResultType = Text\n\n')
    for table, (csv, cols) in TABLES.items():
        write(d / 'tables' / f'{table}.tmdl', table_tmdl(table, csv, cols))
    write(d / 'tables' / f'{C}.tmdl', calendar_tmdl())
    rels = [(T, 'Code département', D, 'Code département'), (P, 'Code département', D, 'Code département'),
            (T, 'Date de raccordement', C, 'Date')]
    write(d / 'relationships.tmdl', ''.join(
        f'relationship {tag("rel", a, b, c)}\n\tfromColumn: {q(a)}.{q(b)}\n\ttoColumn: {q(c)}.{q(e)}\n\n'
        for a, b, c, e in rels))


# ------------------------------------------------------------------ report (PBIR)
def col(entity, prop):
    return {'Column': {'Expression': {'SourceRef': {'Entity': entity}}, 'Property': prop}}


def mea(entity, prop):
    return {'Measure': {'Expression': {'SourceRef': {'Entity': entity}}, 'Property': prop}}


def proj(field):
    k = 'Column' if 'Column' in field else 'Measure'
    e, p = field[k]['Expression']['SourceRef']['Entity'], field[k]['Property']
    return {'field': field, 'queryRef': f'{e}.{p}', 'nativeQueryRef': p}


def lit(v):
    return {'expr': {'Literal': {'Value': v}}}


def visual(vid, vtype, pos, roles, title=None, sort=None, objects=None, year_from=None):
    v = {'visualType': vtype,
         'query': {'queryState': {r: {'projections': [proj(f) for f in fs]} for r, fs in roles.items()}},
         'drillFilterOtherVisuals': True}
    if sort:
        field, direction = sort
        v['query']['sortDefinition'] = {'sort': [{'field': field, 'direction': direction}], 'isDefaultSort': True}
    if objects:
        v['objects'] = objects
    if title:
        v['visualContainerObjects'] = {'title': [{'properties': {'show': lit('true'), 'text': lit(f"'{title}'"),
                                                                 'fontSize': lit('12D')}}]}
    out = {'$schema': f'{SCHEMA}/item/report/definition/visualContainer/1.0.0/schema.json', 'name': vid,
           'position': {'x': pos[0], 'y': pos[1], 'z': pos[4], 'width': pos[2], 'height': pos[3], 'tabOrder': pos[4]},
           'visual': v}
    if year_from:  # visual filter: Année >= year_from
        out['filterConfig'] = {'filters': [{
            'name': f'{vid}f', 'field': col(C, 'Année'), 'type': 'Advanced',
            'filter': {'Version': 2, 'From': [{'Name': 'c', 'Entity': C, 'Type': 0}],
                       'Where': [{'Condition': {'Comparison': {
                           'ComparisonKind': 2,
                           'Left': {'Column': {'Expression': {'SourceRef': {'Source': 'c'}}, 'Property': 'Année'}},
                           'Right': {'Literal': {'Value': f'{year_from}L'}}}}}]}}]}
    return out


def slicer(vid, field, x, z, w=240):
    return visual(vid, 'slicer', (x, 12, w, 64, z), {'Values': [field]},
                  objects={'data': [{'properties': {'mode': lit("'Dropdown'")}}]})


def card(vid, measure, x, z, w=244):
    return visual(vid, 'card', (x, 88, w, 104, z), {'Values': [measure]})


PAGES = [
    ('p1', "Vue d'ensemble", lambda: [
        slicer('p1s1', col(D, 'Région'), 16, 0), slicer('p1s2', col(T, 'Filière'), 268, 1),
        slicer('p1s3', col(T, 'Tension'), 520, 2),
        card('p1c1', mea(T, 'Nb raccordements'), 16, 3),
        card('p1c2', mea(T, 'Puissance raccordée (MW)'), 268, 4),
        card('p1c3', mea(T, 'Part HTA'), 520, 5),
        card('p1c4', mea(T, 'Raccordements dernière année'), 772, 6),
        card('p1c5', mea(T, 'Évolution vs année précédente'), 1024, 7, 240),
        visual('p1v1', 'columnChart', (16, 204, 780, 500, 8),
               {'Category': [col(C, 'Année')], 'Y': [mea(T, 'Nb raccordements')], 'Series': [col(T, 'Tension')]},
               title='Raccordements par année (BT / HTA), installations ≥ 36 kW', sort=(col(C, 'Année'), 'Ascending'),
               year_from=2012),
        visual('p1v2', 'clusteredBarChart', (808, 204, 456, 500, 9),
               {'Category': [col(T, 'Filière')], 'Y': [mea(T, 'Puissance raccordée (MW)')]},
               title='Puissance raccordée par filière (MW)', sort=(mea(T, 'Puissance raccordée (MW)'), 'Descending')),
    ]),
    ('p2', 'Filières', lambda: [
        slicer('p2s1', col(D, 'Région'), 16, 0), slicer('p2s2', col(T, 'Tension'), 268, 1),
        visual('p2v1', 'columnChart', (16, 88, 1248, 360, 2),
               {'Category': [col(C, 'Année')], 'Y': [mea(T, 'Puissance raccordée (MW)')],
                'Series': [col(T, 'Filière')]},
               title='Puissance raccordée par année et par filière (MW)', sort=(col(C, 'Année'), 'Ascending'),
               year_from=2012),
        visual('p2v2', 'tableEx', (16, 460, 1248, 244, 3),
               {'Values': [col(T, 'Filière'), col(T, 'Technologie'), mea(T, 'Nb raccordements'),
                           mea(T, 'Puissance raccordée (MW)'), mea(T, 'Puissance moyenne (kW)'), mea(T, 'Part HTA')]},
               title='Détail par filière et technologie', sort=(mea(T, 'Puissance raccordée (MW)'), 'Descending')),
    ]),
    ('p3', 'Territoires', lambda: [
        slicer('p3s1', col(D, 'Région'), 16, 0), slicer('p3s2', col(T, 'Filière'), 268, 1),
        slicer('p3s3', col(T, 'Tension'), 520, 2),
        visual('p3v1', 'clusteredBarChart', (16, 88, 520, 616, 3),
               {'Category': [col(D, 'Région')], 'Y': [mea(T, 'Nb raccordements')]},
               title='Raccordements par région', sort=(mea(T, 'Nb raccordements'), 'Descending')),
        visual('p3v2', 'tableEx', (548, 88, 716, 616, 4),
               {'Values': [col(D, 'Département'), col(D, 'Région'), mea(T, 'Nb raccordements'),
                           mea(T, 'Raccordements dernière année'), mea(T, 'Évolution vs année précédente'),
                           mea(T, 'Puissance raccordée (MW)'), mea(T, 'Part HTA')]},
               title='Par département', sort=(mea(T, 'Raccordements dernière année'), 'Descending')),
    ]),
    ('p4', 'Postes sources', lambda: [
        slicer('p4s1', col(D, 'Région'), 16, 0), slicer('p4s2', col(D, 'Département'), 268, 1),
        slicer('p4s3', col(T, 'Tension'), 520, 2),
        card('p4c1', mea(T, 'Nb postes source'), 772, 3), card('p4c2', mea(T, 'MW raccordés dernière année'), 1024, 4, 240),
        visual('p4v1', 'tableEx', (16, 204, 1248, 500, 5),
               {'Values': [col(T, 'Poste source'), mea(T, 'Nb raccordements'), mea(T, 'Raccordements dernière année'),
                           mea(T, 'Puissance raccordée (MW)'), mea(T, 'MW raccordés dernière année'),
                           mea(T, 'Part HTA')]},
               title='Postes sources les plus sollicités (tri : MW raccordés la dernière année)',
               sort=(mea(T, 'MW raccordés dernière année'), 'Descending')),
    ]),
    ('p5', 'Petites installations', lambda: [
        slicer('p5s1', col(D, 'Région'), 16, 0),
        card('p5c1', mea(P, 'Nb petites installations'), 268, 1),
        card('p5c2', mea(P, 'Puissance petites installations (MW)'), 520, 2),
        card('p5c3', mea(P, 'Puissance moyenne petites (kW)'), 772, 3),
        visual('p5v1', 'clusteredBarChart', (16, 204, 520, 500, 4),
               {'Category': [col(D, 'Région')], 'Y': [mea(P, 'Nb petites installations')]},
               title='Installations < 36 kW par région (France métropolitaine)',
               sort=(mea(P, 'Nb petites installations'), 'Descending')),
        visual('p5v2', 'tableEx', (548, 204, 716, 500, 5),
               {'Values': [col(D, 'Département'), col(D, 'Région'), mea(P, 'Nb petites installations'),
                           mea(P, 'Puissance petites installations (MW)'), mea(P, 'Puissance moyenne petites (kW)')]},
               title='Par département', sort=(mea(P, 'Nb petites installations'), 'Descending')),
    ]),
]


def build_report(rp):
    d = rp / 'definition'
    wjson(rp / 'definition.pbir', {'$schema': f'{SCHEMA}/item/report/definitionProperties/1.0.0/schema.json',
                                   'version': '4.0',
                                   'datasetReference': {'byPath': {'path': f'../{NAME}.SemanticModel'}}})
    wjson(d / 'version.json', {'$schema': f'{SCHEMA}/item/report/definition/versionMetadata/1.0.0/schema.json',
                               'version': '2.0.0'})
    base, custom = 'CY24SU06', 'ThemeRaccordements.json'
    wjson(d / 'report.json', {
        '$schema': f'{SCHEMA}/item/report/definition/report/1.0.0/schema.json',
        'themeCollection': {'baseTheme': {'name': base, 'reportVersionAtImport': '5.55', 'type': 'SharedResources'},
                            'customTheme': {'name': custom, 'reportVersionAtImport': '5.55',
                                            'type': 'RegisteredResources'}},
        'layoutOptimization': 'None',
        'resourcePackages': [
            {'name': 'SharedResources', 'type': 'SharedResources',
             'items': [{'name': base, 'path': f'BaseThemes/{base}.json', 'type': 'BaseTheme'}]},
            {'name': 'RegisteredResources', 'type': 'RegisteredResources',
             'items': [{'name': custom, 'path': custom, 'type': 'CustomTheme'}]}],
        'settings': {'useStylableVisualContainerHeader': True, 'defaultDrillFilterOtherVisuals': True},
    })
    theme = {'name': 'Raccordements', 'dataColors': COLORS, 'background': '#FFFFFF', 'foreground': '#191919',
             'tableAccent': COLORS[0], 'textClasses': {'label': {'fontFace': 'Segoe UI', 'color': '#191919'}}}
    wjson(rp / 'StaticResources' / 'SharedResources' / 'BaseThemes' / f'{base}.json', {**theme, 'name': base})
    wjson(rp / 'StaticResources' / 'RegisteredResources' / custom, theme)
    wjson(d / 'pages' / 'pages.json', {'$schema': f'{SCHEMA}/item/report/definition/pagesMetadata/1.0.0/schema.json',
                                       'pageOrder': [p[0] for p in PAGES], 'activePageName': PAGES[0][0]})
    for pid, title, visuals in PAGES:
        pd_ = d / 'pages' / pid
        wjson(pd_ / 'page.json', {'$schema': f'{SCHEMA}/item/report/definition/page/1.0.0/schema.json',
                                  'name': pid, 'displayName': title, 'displayOption': 'FitToPage',
                                  'height': 720, 'width': 1280})
        for v in visuals():
            wjson(pd_ / 'visuals' / v['name'] / 'visual.json', v)


if __name__ == '__main__':
    if ROOT.exists():
        shutil.rmtree(ROOT)
    wjson(ROOT / f'{NAME}.pbip', {'$schema': f'{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json', 'version': '1.0',
                                   'artifacts': [{'report': {'path': f'{NAME}.Report'}}],
                                   'settings': {'enableAutoRecovery': True}})
    build_model(ROOT / f'{NAME}.SemanticModel')
    build_report(ROOT / f'{NAME}.Report')
    write(ROOT / '.gitignore', '**/.pbi/localSettings.json\n**/.pbi/cache.abf\n')
    n = sum(1 for _ in ROOT.rglob('visual.json'))
    print(f'Projet généré : {ROOT / (NAME + ".pbip")}  ({len(PAGES)} pages, {n} visuels)  source = {DATA}')
