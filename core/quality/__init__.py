"""Human enrichment & quality control (docs/human-enrichment/).

core.quality.evidence - Evidence Store: sources, claims, conflicts and their history for every catalog card
                        (quality/evidence/<catalog>/<item_id>.json): storage + validator (stage 2).
core.quality.research - Research Engine: official pages -> sources, claims, conflicts and the research status of the
                        new cards (stage 3, observe mode: reported, does not decide publication yet).
core/quality.json     - settings and the kill switch ("enabled": false).
"""
