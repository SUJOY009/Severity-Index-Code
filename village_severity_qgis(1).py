# -*- coding: utf-8 -*-
"""
Village-wise Multi-Indicator Severity Analysis for QGIS
--------------------------------------------------------
Run in QGIS Python Console:
1. Open the joined village polygon layer and make it active.
2. Open Plugins > Python Console.
3. Click Show Editor, open this .py file, then Run Script.

IMPORTANT:
- Review DIRECTION and CATEGORY_MAP before running.
- "high" means higher raw values produce higher severity.
- "low" means lower raw values produce higher severity.
- Categorical mappings are explicit assumptions and must be checked against
  your study methodology.
- The script adds fields to the active layer. Save edits when prompted.
"""

from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsField, QgsFields, QgsFeature, QgsVectorLayer, QgsProject,
    QgsGraduatedSymbolRenderer, QgsRendererRange, QgsSymbol,
    QgsWkbTypes
)
import math
import re

# ---------------- USER SETTINGS ----------------

N_CLASSES = 5
VILLAGE_FIELD_CANDIDATES = ["Village", "village", "VILLAGE", "Name", "name"]

# Direction rules for numeric indicators.
# high = higher value is more severe; low = lower value is more severe.
# These are initial working assumptions, NOT a substitute for your methodology.
DIRECTION = {
    "Population": "high",
    "Households": "high",
    "Literacy": "low",
    "Elderly_Pct": "high",
    "Children_Pct": "high",
    "Disabled_Pct": "high",
    "Female_Pct": "high",  # REVIEW: female share alone may not imply vulnerability
    "Income_Level (BPL %)": "high",
    "Building_Count": "high",  # REVIEW: may be exposure, not vulnerability
    "Agricultural_Land_Pct": "high",  # REVIEW according to livelihood context
    "Flood_Depth_M": "high",
    "Affected_Pop_Pct": "high",
    "Shelter_Capacity": "low",
    "Functional_Deep_Tube_Wells": "low",
    "Safe_Drinking_Water_Access_Pct": "low",
    "Family_Size_Avg": "high",
    "School_Count": "low",
    "Market_Count": "low",
    "Fish_Ponds": "high",  # REVIEW: context dependent
    "Warning_Lead_Time_Min": "low",  # less lead time = more severe
    "Electricity_Access_Pct": "low",
    "Dist_River_KM": "low",
    "Elevation_M": "low",
    "Health_Centers": "low",
    "Shelter_Count": "low",
}

# Explicit category-to-severity mappings: 1=Very Low, 5=Very High.
# These are starting assumptions; verify with your study's definitions.
CATEGORY_MAP = {
    "Livelihood_Diversity": {
        "High": 1, "Medium": 3, "Low": 5
    },
    "Road_Accessibility": {
        "Good": 1, "Fair": 3, "Poor": 5
    },
    "Embankment_Condition": {
        "Stable": 1, "Vulnerable": 3, "Critical": 5
    },
    "Flood_Frequency": {
        "4-5 Years": 1, "3-4 Years": 3, "2-3 Years": 5
    },
    "Flood_Duration_Hr": {
        "72 hrs": 1, "96 hrs": 2, "144 hrs": 3, "168 hrs": 4, "240 hrs": 5
    },
    "Warning_System": {
        "High": 1, "Medium": 3, "Low": 5, "None": 5
    },
    "Shelter_Accessibility": {
        "Easy": 1, "Moderate": 3, "Difficult": 5
    },
    "Employment_Status": {
        "Permanent": 1, "Regular": 2, "Seasonal": 4, "Casual": 5, "Unemployed": 5
    },
    "Livestock_Areas": {
        "Low": 1, "Medium": 3, "High": 5
    },
    "Emergency_Transport": {
        "Good": 1, "Fair": 3, "Poor": 5
    },
    "Communication_Facilities": {
        "Good": 1, "Fair": 3, "Poor": 5, "None": 5
    },
    "Preparedness_Training": {
        "Active": 1, "Partial": 3, "None": 5
    },
    "Mock_Drills": {
        "Annual": 2, "Bi-Annual": 1, "None": 5
    },
    "Community_Awareness": {
        "High": 1, "Medium": 3, "Low": 5
    },
    "Emergency_Equipment": {
        "Advanced": 1, "Standard": 3, "Basic": 5, "None": 5
    },
    "Relief_Materials": {
        "High": 1, "Standard": 3, "Basic": 5, "None": 5
    },
    "Emergency_Response_Team": {
        "Active": 1, "Passive": 4, "None": 5
    },
    "Disaster_Management_Committee": {
        "Yes": 1, "No": 5
    },
    "Evacuation_Plan": {
        "Yes": 1, "No": 5
    },
    "Government_NGO_Support": {
        "High": 1, "Medium": 3, "Low": 5, "None": 5
    },
}

# Fields that are identifiers or should not be included as indicators.
EXCLUDE_FIELDS = {"Village"}

# ---------------- HELPER FUNCTIONS ----------------

def clean_name(s):
    return re.sub(r"[^A-Za-z0-9_]", "_", str(s))

def find_field(layer, base_name):
    """Find exact field or a joined field ending in the CSV column name."""
    names = [f.name() for f in layer.fields()]
    if base_name in names:
        return base_name
    matches = [n for n in names if n.endswith(base_name)]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        print("Ambiguous field:", base_name, "matches:", matches)
    return None

def numeric(v):
    if v is None:
        return None
    try:
        if isinstance(v, str):
            v = v.strip().replace(",", "")
            if not v:
                return None
        x = float(v)
        if math.isnan(x) or math.isinf(x):
            return None
        return x
    except Exception:
        return None

def severity_numeric(value, minimum, maximum, direction):
    """Equal-interval severity from 1 to 5, with ties handled."""
    if value is None:
        return None
    if maximum == minimum:
        return 3
    if direction == "high":
        fraction = (value - minimum) / (maximum - minimum)
    else:
        fraction = (maximum - value) / (maximum - minimum)
    fraction = max(0.0, min(1.0, fraction))
    return min(5, max(1, int(math.floor(fraction * N_CLASSES)) + 1))

def colour_for_score(score):
    # 1 = very low severity (white), 5 = very high severity (deep red)
    palette = {
        1: "#ffffff",
        2: "#fddbc7",
        3: "#f4a582",
        4: "#d6604d",
        5: "#b2182b",
    }
    return QColor(palette[int(score)])

# ---------------- MAIN ----------------

layer = iface.activeLayer()
if layer is None or not layer.isValid():
    raise Exception("Please make your joined village polygon layer active first.")

if layer.geometryType() != QgsWkbTypes.PolygonGeometry:
    print("WARNING: Active layer is not a polygon layer.")

village_field = None
for candidate in VILLAGE_FIELD_CANDIDATES:
    village_field = find_field(layer, candidate)
    if village_field:
        break

if not village_field:
    print("WARNING: Village name field not found. Ranking will still be generated.")

# Resolve source fields and decide which indicators can be processed.
numeric_fields = {}
categorical_fields = {}
skipped = []

for base, direction in DIRECTION.items():
    actual = find_field(layer, base)
    if actual:
        numeric_fields[base] = actual
    else:
        skipped.append(base)

for base, mapping in CATEGORY_MAP.items():
    actual = find_field(layer, base)
    if actual:
        categorical_fields[base] = actual
    else:
        skipped.append(base)

if not numeric_fields and not categorical_fields:
    raise Exception(
        "No configured indicator fields found. Check the joined field names "
        "and CSV join prefix in the layer's attribute table."
    )

# Build per-feature score dictionary before editing.
features = list(layer.getFeatures())
if not features:
    raise Exception("The active layer contains no features.")

score_by_fid = {}
indicator_names = []

# Numeric indicators: calculate using layer-wide min/max.
numeric_stats = {}
for base, actual in numeric_fields.items():
    vals = [numeric(f[actual]) for f in features]
    vals = [v for v in vals if v is not None]
    if not vals:
        skipped.append(base + " (no numeric values)")
        continue
    numeric_stats[base] = (min(vals), max(vals), DIRECTION[base])
    indicator_names.append(base)

for base in categorical_fields:
    indicator_names.append(base)

for feat in features:
    score_by_fid[feat.id()] = {}

    for base, actual in numeric_fields.items():
        if base not in numeric_stats:
            continue
        val = numeric(feat[actual])
        mn, mx, direction = numeric_stats[base]
        score_by_fid[feat.id()][base] = severity_numeric(val, mn, mx, direction)

    for base, actual in categorical_fields.items():
        raw = feat[actual]
        mapping = CATEGORY_MAP[base]
        if raw is None:
            score = None
        else:
            score = mapping.get(str(raw).strip())
        score_by_fid[feat.id()][base] = score

# Overall score is arithmetic mean of available indicator scores.
overall = {}
for feat in features:
    vals = [
        v for v in score_by_fid[feat.id()].values()
        if v is not None
    ]
    overall[feat.id()] = (sum(vals) / len(vals)) if vals else None

# Ranking: rank 1 is highest overall severity.
valid = [(fid, val) for fid, val in overall.items() if val is not None]
valid.sort(key=lambda x: x[1], reverse=True)
rank_by_fid = {}
previous = None
rank = 0
for position, (fid, val) in enumerate(valid, start=1):
    if previous is None or val != previous:
        rank = position
    rank_by_fid[fid] = rank
    previous = val

# Add output fields to active layer.
new_fields = []
for base in indicator_names:
    new_fields.append(QgsField("S_" + clean_name(base)[:48], QVariant.Int))
new_fields.extend([
    QgsField("Overall_Sev", QVariant.Double, len=10, prec=3),
    QgsField("Sev_Rank", QVariant.Int),
])

if not layer.isEditable():
    if not layer.startEditing():
        raise Exception("Could not start editing the active layer.")

existing_names = {f.name() for f in layer.fields()}
fields_to_add = [f for f in new_fields if f.name() not in existing_names]
if fields_to_add:
    layer.addAttribute(fields_to_add[0])
    # Add remaining fields individually to preserve compatibility.
    for fld in fields_to_add[1:]:
        layer.addAttribute(fld)
    layer.updateFields()

# Map output field names to indices.
output_indices = {}
for base in indicator_names:
    out_name = "S_" + clean_name(base)[:48]
    idx = layer.fields().indexFromName(out_name)
    if idx >= 0:
        output_indices[base] = idx

overall_idx = layer.fields().indexFromName("Overall_Sev")
rank_idx = layer.fields().indexFromName("Sev_Rank")

for feat in features:
    fid = feat.id()
    for base, idx in output_indices.items():
        layer.changeAttributeValue(fid, idx, score_by_fid[fid].get(base))
    if overall_idx >= 0:
        layer.changeAttributeValue(fid, overall_idx, overall[fid])
    if rank_idx >= 0:
        layer.changeAttributeValue(fid, rank_idx, rank_by_fid.get(fid))

# Create graduated renderers for each score field (5 severity classes).
labels = {
    1: "Very Low",
    2: "Low",
    3: "Moderate",
    4: "High",
    5: "Very High",
}
for base, idx in output_indices.items():
    field_name = layer.fields().at(idx).name()
    ranges = []
    for score in range(1, 6):
        symbol = QgsSymbol.defaultSymbol(layer.geometryType())
        symbol.setColor(colour_for_score(score))
        ranges.append(
            QgsRendererRange(
                score - 0.5, score + 0.5, symbol,
                labels[score] + " (" + str(score) + ")"
            )
        )
    renderer = QgsGraduatedSymbolRenderer(field_name, ranges)
    renderer.setMode(QgsGraduatedSymbolRenderer.Custom)
    # Apply per-field renderer to the layer only if requested separately;
    # a single QGIS layer can display one renderer at a time.
    # Store each indicator renderer as a named style for later switching.
    style_name = "Severity_" + clean_name(base)[:35]
    layer.setRenderer(renderer)
    layer.styleManager().addStyleFromLayer(style_name)
    layer.triggerRepaint()

# Set final display to Overall Severity if field exists.
if overall_idx >= 0:
    # Overall score is continuous 1-5; classify into five fixed classes.
    ranges = []
    for score in range(1, 6):
        symbol = QgsSymbol.defaultSymbol(layer.geometryType())
        symbol.setColor(colour_for_score(score))
        ranges.append(
            QgsRendererRange(
                score - 0.5, score + 0.5, symbol,
                labels[score] + " (" + str(score) + ")"
            )
        )
    layer.setRenderer(QgsGraduatedSymbolRenderer("Overall_Sev", ranges))
    layer.triggerRepaint()

print("--------------------------------------------------")
print("Severity analysis finished.")
print("Features processed:", len(features))
print("Numeric indicators processed:", len(numeric_stats))
print("Categorical indicators processed:", len(categorical_fields))
print("Overall ranking field: Sev_Rank (1 = highest severity)")
print("Overall score field: Overall_Sev (1 to 5)")
if skipped:
    print("Fields not found / skipped:", sorted(set(skipped)))
print("IMPORTANT: Save edits to persist the new fields.")
print("Review DIRECTION and CATEGORY_MAP against your research method.")
print("--------------------------------------------------")
