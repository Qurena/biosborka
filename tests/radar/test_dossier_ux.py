import json

import pytest

from app.radar import dossier, snapshot


@pytest.fixture(scope="module")
def release_b():
    path = snapshot.DEFAULT_OUT / "radar_2026-10-01_2026-11-28_r2.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_bms_decision_program_stage_and_patent_sources(release_b):
    doc = dossier.build(release_b, "BMS986365")
    decision = doc["decision"]
    assert decision["action"] == "наблюдать" and decision["decided_by"]
    assert decision["reference"]["url"] == "https://doi.org/10.1016/j.annonc.2024.09.005"

    sections = doc["sections"]
    program = sections["drug_and_regimen"]["program_stage"]
    assert (program["nct_id"], program["phase"]) == ("NCT06764485", "Phase 3")
    assert program["published_at"] == "2026-09-30"
    assert "Docetaxel" in program["controls"]
    assert doc["molecule"]["chembl"]["max_phase"] == 1
    assert any(p["id"] == "EA044376B1" for p in sections["patent_documents"])


def test_qa102_export_matches_decision_and_filters_unrelated_paper(release_b):
    doc = dossier.build(release_b, "QA102")
    assert doc["decision"]["source"] == "Автоматическая гипотеза"
    assert doc["decision"]["status"] == "Требует проверки"
    assert doc["sections"]["clinical_readout"]["analysed"] == 108
    assert doc["molecule"]["publications"]["count"] == 0

    markdown = dossier.to_markdown(doc)
    assert "Автоматическая гипотеза, Требует проверки" in markdown
    assert "решение команды «наблюдать»" not in markdown
    assert doc["sections"]["product_hypothesis"]["revision_trigger"] in markdown
    assert "NCT05536752" in doc["sections"]["product_hypothesis"]["revision_trigger"]
    assert "34771876" not in markdown
    assert release_b["enrichment"]["QA102"]["publications"]["count"] == 1
